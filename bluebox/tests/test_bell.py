import pathlib, random, sys
ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import pytest
from bluebox import bell
import rp13_codec as codec


def mesh(loss=0.0):
    air = bell.Air(loss=loss, seed=4)
    a = air.join(bell.Asker(100, rng=random.Random(9)))
    have = air.join(bell.Responder(201)); none = air.join(bell.Responder(202))
    mute = air.join(bell.Responder(203, mute=True))
    for r in (have, none, mute):
        air.send(r.beacon(), 10, r)
    return air, a, have, none, mute


def test_sigil_shape_and_stability():
    s = bell.sigil(b"hello")
    assert bell.is_sigil(s) and s == bell.sigil(b"hello") and s != bell.sigil(b"hello!")
    assert not bell.is_sigil("ILOU00") and not bell.is_sigil("ABC")


def test_three_outcomes_are_all_evidence():
    air, a, have, none, mute = mesh()
    s = have.offer(b"Venice Beach mesh says hi.")
    air.send([a.ring(s, 100)], 100, a)
    (r,) = a.settle(5000)
    assert r.outcomes == {201: "HAVE", 202: "NONE", 203: "SILENT"}
    assert r.content == b"Venice Beach mesh says hi."


def test_every_frame_is_canonical_and_admitted():
    air, a, have, *_ = mesh()
    s = have.offer(bytes(range(200)))
    air.send([a.ring(s, 100)], 100, a)
    assert all(len(bytes.fromhex(h)) == 13 and codec.decode(bytes.fromhex(h)) for _, _, h in air.log)
    assert a.settle(5000)[0].content == bytes(range(200))


def test_lying_node_is_caught_by_the_sigil():
    air, a, have, *_ = mesh()
    s = bell.sigil(b"the real thing")
    have.store[s] = b"a forgery"                      # claims the sigil, wrong bytes
    air.send([a.ring(s, 100)], 100, a)
    r = a.settle(5000)[0]
    assert r.outcomes[201] == "BAD" and r.content is None


def test_silence_before_deadline_is_not_yet_a_verdict():
    air, a, *_ = mesh()
    air.send([a.ring("ZZZZZZ", 100, wait_ms=3000)], 100, a)
    assert a.settle(2000) == []
    assert a.settle(3100)[0].outcomes == {201: "NONE", 202: "NONE", 203: "SILENT"}


def test_full_size_and_too_big():
    r = bell.Responder(9)
    r.offer(b"x" * bell.MAX_BYTES)
    with pytest.raises(ValueError):
        r.offer(b"x" * (bell.MAX_BYTES + 1))


def test_constellation_round_trip_through_the_mesh():
    content = bytes(random.Random(1).getrandbits(8) for _ in range(5000))
    root, store = bell.constellation(content)
    air, a, have, *_ = mesh()
    have.store.update(store)
    air.send([a.ring(root, 100)], 100, a)
    manifest = a.settle(5000)[0].content.decode().split()
    assert manifest[0] == "BXC1" and int(manifest[1]) == 5000
    got, t = b"", 6000
    for s in manifest[2:]:
        air.send([a.ring(s, t)], t, a)
        got += a.settle(t + 5000)[0].content
        t += 6000
    assert got == content


def test_fax_page_by_sigil():
    img = bytes((x * 37) & 0xFF for x in range(600))   # an 80x60 RP-13 fax framebuffer
    air, a, have, *_ = mesh()
    s = have.offer(img)
    air.send([a.ring(s, 100)], 100, a)
    assert a.settle(5000)[0].content == img


def test_survives_some_loss_or_reports_silence():
    air, a, have, *_ = mesh(loss=0.2)
    s = have.offer(b"lossy air")
    air.send([a.ring(s, 100)], 100, a)
    r = a.settle(5000)[0]
    assert set(r.outcomes.values()) <= {"HAVE", "NONE", "SILENT"}
    if r.outcomes.get(201) == "HAVE":
        assert r.content == b"lossy air"
