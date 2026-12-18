"""Routes: how BlueBox relearns a path when a relay dies.

Adapted from MeshCore's route finding ("How does MeshCore find new routes",
blog.meshcore.io, 2026-12-16) and fitted to BlueBox's Exchange:

  saved path  The sender keeps an outgoing path per destination. A DIRECT packet
              carries that list; each listed relay removes itself and forwards.
              A relay that is not listed hears it and stays quiet.
  flood       The path starts empty. Each relay that forwards appends its own id,
              so the copy that arrives carries a record of the hops it took.
  report      The destination answers a DATA packet with a REPORT: the ACK plus the
              *forward* path the data took, sent back as a flood. Even if the report
              comes home another way, it describes the outbound journey. Links can
              work in one direction only, so Exchange records these as directed hops.
  retry       No report by the deadline means "unconfirmed", never "lost": the data
              or the report may be the one that died. Retry direct, then flood.
              Nothing is counted against a link until evidence says so.
  reset       Forget the path, keep the contact.

What BlueBox adds, because the topology is the system:
  * Lease-aware skip. If the Exchange says the first relay on the saved path has
    gone quiet past its lease, the sender floods at once instead of spending its
    direct retries on a relay that is not there.
  * No-alternate warning. If that relay is a single point of failure in the observed
    graph, the result says so: a flood may not find another way.

The envelope is transport framing, like the audio-FSK preamble/CRC. It carries
exactly one canonical 13-byte RP-13 frame and never alters it. RP-13 v1 is
unauthenticated, so relay ids in a path are claims, not identity.
"""
from __future__ import annotations

import struct
from dataclasses import dataclass, field

MAGIC = b"BR"
VERSION = 1
FLOOD, DIRECT, REPORT = 0, 1, 2
KIND_NAMES = {FLOOD: "flood", DIRECT: "direct", REPORT: "report"}
MAX_PATH = 8
SAME = None          # report marker: "your saved path worked"
FRAME = 13


@dataclass
class Envelope:
    kind: int
    src: int
    dst: int
    msg_id: int
    hops_left: int
    path: list = field(default_factory=list)       # DIRECT: still to visit; FLOOD/REPORT: visited
    forward: list = field(default_factory=list)    # REPORT only: the path the data took
    frame: bytes = b""                             # DATA only: one RP-13 frame

    def pack(self) -> bytes:
        if len(self.path) > MAX_PATH or (self.forward is not None and len(self.forward) > MAX_PATH):
            raise ValueError("path longer than 8 hops")
        if self.kind in (FLOOD, DIRECT) and len(self.frame) != FRAME:
            raise ValueError("a data envelope carries exactly one 13-byte RP-13 frame")
        out = MAGIC + struct.pack(">BBHHHBB", VERSION, self.kind, self.src, self.dst,
                                  self.msg_id, self.hops_left, len(self.path))
        out += b"".join(struct.pack(">H", h) for h in self.path)
        if self.kind == REPORT:
            if self.forward is SAME:
                out += b"\xff"
            else:
                out += bytes([len(self.forward)]) + b"".join(struct.pack(">H", h) for h in self.forward)
        else:
            out += self.frame
        return out

    @classmethod
    def unpack(cls, raw: bytes) -> "Envelope":
        raw = bytes(raw)
        if raw[:2] != MAGIC or len(raw) < 12 or raw[2] != VERSION:
            raise ValueError("not a BlueBox route envelope")
        _, kind, src, dst, mid, hops, n = struct.unpack(">BBHHHBB", raw[2:12])
        if kind not in KIND_NAMES or n > MAX_PATH:
            raise ValueError("bad kind or path length")
        at = 12
        path = [struct.unpack(">H", raw[at + 2 * i:at + 2 * i + 2])[0] for i in range(n)]
        at += 2 * n
        env = cls(kind, src, dst, mid, hops, path)
        if kind == REPORT:
            m = raw[at]
            if m == 0xFF and len(raw) == at + 1:
                env.forward = SAME
                m = None
            elif m > MAX_PATH or len(raw) != at + 1 + 2 * m:
                raise ValueError("bad report")
            else:
                env.forward = [struct.unpack(">H", raw[at + 1 + 2 * i:at + 3 + 2 * i])[0] for i in range(m)]
        else:
            env.frame = raw[at:]
            if len(env.frame) != FRAME:
                raise ValueError("a data envelope carries exactly one 13-byte RP-13 frame")
        if len(path) != len(set(path)):
            raise ValueError("path repeats a hop")
        return env


@dataclass
class Pending:
    dst: int
    frame: bytes
    deadline_ms: int
    direct_left: int
    flood_left: int
    mode: str
    tries: list = field(default_factory=list)


class Router:
    """One node's routing brain. `send` is a callable(bytes) that puts raw bytes
    on every link this node has (a radio, a hub socket); the medium decides who hears."""

    def __init__(self, node_id: int, send, *, relay: bool = False, operator=None,
                 hop_limit: int = 6, timeout_ms: int = 4_000, direct_tries: int = 2,
                 flood_tries: int = 1, deliver=None):
        if not 1 <= node_id <= 0xFFFE:
            raise ValueError("node_id must be 1..65534")
        self.id, self.send, self.relay, self.operator = node_id, send, relay, operator
        self.hop_limit, self.timeout_ms = hop_limit, timeout_ms
        self.direct_tries, self.flood_tries = direct_tries, flood_tries
        self.deliver = deliver or (lambda src, frame, env: None)
        self.paths: dict[int, list] = {}        # dst -> saved outgoing path (relay ids)
        self.pending: dict[int, Pending] = {}   # msg_id -> what we wait on
        self.seen: set = set()                  # (kind, src, msg_id) already handled
        self.events: list = []                  # human-readable history
        self._next = 1

    # ---------------- sending ----------------
    def reset_path(self, dst: int):
        self.paths.pop(dst, None)
        self.events.append(("reset", dst))

    def _lease_gone(self, relay_id: int, now_ms: int) -> bool:
        op = self.operator
        if op is None:
            return False
        n = op.nodes.get(relay_id)
        return n is None or now_ms - n.last_seen_ms >= op.lease_ms

    def _no_alternate(self, relay_id: int) -> bool:
        return self.operator is not None and relay_id in self.operator.articulation_points()

    def message(self, dst: int, frame: bytes, now_ms: int) -> dict:
        frame = bytes(frame)
        if len(frame) != FRAME:
            raise ValueError("one 13-byte RP-13 frame")
        mid = self._next
        self._next = self._next % 0xFFFF + 1
        p = Pending(dst, frame, 0, self.direct_tries, self.flood_tries, "")
        self.pending[mid] = p
        note = self._attempt(mid, now_ms)
        return {"msg_id": mid, **note}

    def _attempt(self, mid: int, now_ms: int) -> dict:
        p = self.pending[mid]
        path = self.paths.get(p.dst)
        note = {}
        if path and p.direct_left > 0 and self._lease_gone(path[0], now_ms):
            note = {"skipped_direct": True, "why": f"relay {path[0]} is past its lease in the Exchange"}
            if self._no_alternate(path[0]):
                note["warning"] = f"relay {path[0]} is a single point of failure; a flood may find no other way"
            p.direct_left = 0
        if path and p.direct_left > 0:
            p.direct_left -= 1
            p.mode = "direct"
            env = Envelope(DIRECT, self.id, p.dst, mid, len(path) + 1, list(path), frame=p.frame)
        elif p.flood_left > 0:
            p.flood_left -= 1
            p.mode = "flood"
            env = Envelope(FLOOD, self.id, p.dst, mid, self.hop_limit, [], frame=p.frame)
        else:
            del self.pending[mid]
            self.events.append(("unconfirmed", p.dst, mid))
            return {"mode": "unconfirmed",
                    "why": "no report; the data or the report may have been lost, so no link is blamed"}
        p.deadline_ms = now_ms + self.timeout_ms
        p.tries.append(p.mode)
        self.events.append((p.mode, p.dst, mid))
        self.send(env.pack())
        return {"mode": p.mode, **note}

    def tick(self, now_ms: int) -> list:
        out = []
        for mid in [m for m, p in self.pending.items() if now_ms >= p.deadline_ms]:
            out.append({"msg_id": mid, **self._attempt(mid, now_ms)})
        return out

    # ---------------- receiving ----------------
    def receive(self, raw: bytes, now_ms: int):
        try:
            env = Envelope.unpack(raw)
        except (ValueError, IndexError, struct.error):
            return None
        key = (env.kind if env.kind == REPORT else 0, env.src, env.msg_id)
        if env.dst == self.id:
            if key in self.seen:
                return None                      # first copy wins; later copies are echoes
            self.seen.add(key)
            return self._arrive(env, now_ms)
        if not self.relay or env.src == self.id:
            return None
        if env.kind == DIRECT:
            if not env.path or env.path[0] != self.id:
                return None                      # heard it, not asked to carry it
            fwd = Envelope(DIRECT, env.src, env.dst, env.msg_id, env.hops_left - 1, env.path[1:], frame=env.frame)
        else:
            if key in self.seen or env.hops_left <= 1 or self.id in env.path or len(env.path) >= MAX_PATH:
                return None
            self.seen.add(key)
            fwd = Envelope(env.kind, env.src, env.dst, env.msg_id, env.hops_left - 1,
                           env.path + [self.id], env.forward, env.frame)
        self.send(fwd.pack())
        return "relayed"

    def _arrive(self, env: Envelope, now_ms: int):
        if env.kind == REPORT:
            p = self.pending.pop(env.msg_id, None)
            if p is None or p.dst != env.src:
                return None
            old = self.paths.get(p.dst)
            if env.forward is SAME:
                if p.mode != "direct" or old is None:
                    return None              # SAME only answers a direct attempt
                env.forward = list(old)
            self.paths[p.dst] = list(env.forward)
            self.events.append(("confirmed", p.dst, env.msg_id, list(env.forward)))
            if self.operator is not None and hasattr(self.operator, "observe_path"):
                self.operator.observe_path([self.id] + env.forward + [p.dst], now_ms=now_ms)
            return {"confirmed": env.msg_id, "path": list(env.forward), "was": old, "tries": p.tries}
        self.deliver(env.src, env.frame, env)
        # FLOOD: the record of relays it crossed. DIRECT: its list was used up on the way,
        # so the report says SAME (the sender's saved path worked) instead of a list.
        forward = list(env.path) if env.kind == FLOOD else SAME
        rep = Envelope(REPORT, self.id, env.src, env.msg_id, self.hop_limit, [], forward, b"")
        self.send(rep.pack())
        return {"delivered": env.msg_id, "from": env.src, "via": forward}
