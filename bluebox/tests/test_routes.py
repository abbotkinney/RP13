import pathlib, sys
ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import pytest
import bluebox  # noqa: F401  (vendor path)
import rp13_codec as codec
from bluebox.routes import Router, Envelope, FLOOD, DIRECT, REPORT, SAME
from bluebox.exchange import Operator, Node

X, Y, A, B = 1, 2, 10, 20
HELLO = codec.pack_hello(X, codec.CAP_WEB, 0, 42)


class Medium:
    """Who hears whom. hears[(a, b)] means b hears a. Delivery is in queue order."""
    def __init__(self, edges):
        self.edges, self.alive, self.r, self.q, self.on_air = list(edges), set(), {}, [], 0

    def add(self, nid, **kw):
        self.r[nid] = Router(nid, lambda raw, n=nid: self.q.append((n, raw)), **kw)
        self.alive.add(nid)
        return self.r[nid]

    def run(self, now=0):
        while self.q:
            src, raw = self.q.pop(0)
            self.on_air += 1
            for a, b in self.edges:
                if a == src and src in self.alive and b in self.alive:
                    self.r[b].receive(raw, now)


def diamond(**xkw):
    both = lambda p, q: [(p, q), (q, p)]
    m = Medium(both(X, A) + both(X, B) + both(A, Y) + both(B, Y))
    got = []
    x = m.add(X, **xkw); y = m.add(Y, deliver=lambda s, f, e: got.append((s, f)))
    m.add(A, relay=True); m.add(B, relay=True)
    return m, x, y, got


def last(router, kind):
    return [e for e in router.events if e[0] == kind][-1]


def test_envelope_round_trip_and_limits():
    e = Envelope(FLOOD, X, Y, 7, 5, [A, B], frame=HELLO)
    assert Envelope.unpack(e.pack()) == e
    r = Envelope(REPORT, Y, X, 7, 5, [B], [A])
    assert Envelope.unpack(r.pack()).forward == [A]
    assert Envelope.unpack(Envelope(REPORT, Y, X, 7, 5, [], SAME).pack()).forward is SAME
    with pytest.raises(ValueError):
        Envelope(FLOOD, X, Y, 1, 5, [], frame=HELLO[:12]).pack()
    with pytest.raises(ValueError):
        Envelope.unpack(Envelope(FLOOD, X, Y, 1, 5, [A, A], frame=HELLO).pack())
    with pytest.raises(ValueError):
        Envelope.unpack(b"BR\x02" + bytes(20))


def test_first_message_floods_and_learns_a_path():
    m, x, y, got = diamond()
    assert x.message(Y, HELLO, 0)["mode"] == "flood"
    m.run()
    assert got == [(X, HELLO)] and codec.decode(got[0][1])["opcode"] == codec.OP_HELLO
    assert x.paths[Y] == [A]                        # first copy in came through A
    assert not x.pending


def test_saved_path_goes_direct_and_unlisted_relay_stays_quiet():
    m, x, y, got = diamond()
    x.message(Y, HELLO, 0); m.run()
    relayed_by_b = []
    orig = m.r[B].receive
    m.r[B].receive = lambda raw, now: relayed_by_b.append(orig(raw, now))
    assert x.message(Y, HELLO, 10)["mode"] == "direct"
    m.run(10)
    assert "relayed" not in relayed_by_b[:1]        # B heard the direct packet and did nothing
    assert last(x, "confirmed")[3] == [A] and len(got) == 2


def test_relay_dies_then_flood_finds_b():
    m, x, y, got = diamond()
    x.message(Y, HELLO, 0); m.run()
    assert x.paths[Y] == [A]
    m.alive.discard(A)                              # repeater A goes offline
    x.message(Y, HELLO, 1000); m.run(1000)
    assert x.pending                                # unconfirmed, not lost
    for t in (5000, 9000):
        x.tick(t); m.run(t)
    assert x.paths[Y] == [B]
    assert last(x, "confirmed")[3] == [B]
    tries = [e[0] for e in x.events if e[0] in ("direct", "flood")][1:]
    assert tries == ["direct", "direct", "flood"]
    x.message(Y, HELLO, 10_000); m.run(10_000)     # next one goes straight through B
    assert [e[0] for e in x.events][-2:] == ["direct", "confirmed"] and last(x, "confirmed")[3] == [B]


def test_exchange_lease_skips_doomed_direct_attempts():
    op = Operator(host_id=X, lease_ms=45_000)
    m, x, y, got = diamond(operator=op)
    x.message(Y, HELLO, 0); m.run()
    op.nodes[A] = Node(A, last_seen_ms=0)           # A last heard at t=0
    op.nodes[B] = Node(B, last_seen_ms=59_000)
    m.alive.discard(A)
    note = x.message(Y, HELLO, 60_000)
    assert note["mode"] == "flood" and note["skipped_direct"]
    m.run(60_000)
    assert x.paths[Y] == [B] and not x.pending      # zero timeouts spent
    assert op.hops[(X, B)]["reports"] == 1 and op.hops[(B, Y)]["reports"] == 1


def test_no_alternate_warning_when_relay_is_a_single_point_of_failure():
    op = Operator(host_id=X, lease_ms=45_000)
    m, x, y, got = diamond(operator=op)
    x.message(Y, HELLO, 0); m.run()
    op.nodes[A] = Node(A, last_seen_ms=0)
    op.links[(X, A, "lora")] = None; op.links[(A, Y, "lora")] = None   # observed graph: X - A - Y only
    note = x.message(Y, HELLO, 60_000)
    assert "single point of failure" in note["warning"]


def test_report_describes_the_outbound_journey_on_a_one_way_mesh():
    # X -> A -> Y works only that way; Y -> B -> X carries the way home.
    op = Operator(host_id=X)
    m = Medium([(X, A), (A, Y), (Y, B), (B, X)])
    x = m.add(X, operator=op); m.add(Y); m.add(A, relay=True); m.add(B, relay=True)
    x.message(Y, HELLO, 0); m.run()
    assert x.paths[Y] == [A]                        # not [B], even though the report came via B
    assert (X, A) in op.hops and (A, Y) in op.hops and (Y, B) not in op.hops


def test_lost_report_leaves_route_and_links_alone():
    op = Operator(host_id=X)
    both = lambda p, q: [(p, q), (q, p)]
    m = Medium(both(X, A) + [(A, Y), (B, Y)] + both(X, B))   # Y hears, nobody hears Y
    got = []
    x = m.add(X, operator=op); m.add(Y, deliver=lambda s, f, e: got.append(s))
    m.add(A, relay=True); m.add(B, relay=True)
    x.paths[Y] = [A]
    x.message(Y, HELLO, 0); m.run()
    for t in (4000, 8000, 12_000):
        x.tick(t); m.run(t)
    assert got and len(got) == 1                    # Y has the text; duplicates were echoes
    assert x.paths[Y] == [A] and not x.pending      # route kept; nothing blamed
    assert last(x, "unconfirmed")[1] == Y and op.hops == {}


def test_flood_cannot_loop():
    ring = [(A, B), (B, 30), (30, A), (B, A), (30, B), (A, 30), (X, A)]
    m = Medium(ring); x = m.add(X); m.add(Y)
    for n in (A, B, 30):
        m.add(n, relay=True)
    x.message(Y, HELLO, 0); m.run()
    assert m.on_air <= 1 + 3                        # each relay forwards a flood once
