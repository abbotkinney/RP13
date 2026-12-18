import json, os, pathlib, random, socket, subprocess, sys, time, urllib.request, urllib.error
import pytest

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
for k in ("http_proxy", "https_proxy", "HTTP_PROXY", "HTTPS_PROXY", "all_proxy", "ALL_PROXY"):
    os.environ.pop(k, None)
os.environ["NO_PROXY"] = os.environ["no_proxy"] = "*"

import bluebox  # noqa: F401  (vendor path)
import rp13_codec as codec
from bluebox.switchboard import Switchboard, Receiver, fb_hash
from bluebox.exchange import Operator
from bluebox import crunch, btfax
from bluebox.scout import Scout, load_anchors

ANCH = load_anchors(None)
AH = codec.anchors_crc32(ANCH)
FAXCAPS = codec.CAP_FAX | codec.CAP_TABLE | codec.CAP_GPS


def img(seed):
    r = random.Random(seed); return bytes(r.getrandbits(8) for _ in range(600))


# ---------------- vendored contract ----------------
def test_vendor_vectors_still_pass():
    v = json.loads((ROOT / "vendor" / "vectors.json").read_text())
    n = 0
    for vec in v["vectors"]:
        raw = bytes.fromhex(vec.get("hex") or vec.get("frame_hex") or "")
        exp = vec.get("expected") or {}
        if len(raw) == 13 and "opcode" in exp:
            d = codec.decode(raw, strict=False)
            assert d is not None and d["opcode"] == int(str(exp["opcode"]), 16)
            n += 1
    assert n > 0


def test_every_planned_frame_is_canonical():
    sb = Switchboard(12, ANCH, FAXCAPS)
    for f in sb.plan_image(1, img(1)).frames + sb.plan_position(1, 339900000, -1184800000).frames:
        assert len(f) == 13 and codec.decode(f) is not None


# ---------------- switchboard decisions ----------------
def test_position_prefers_table_ptr_only_when_safe():
    sb = Switchboard(12, ANCH, FAXCAPS)
    lat, lon = 339800000 + 45000 * 3 + 120, -1184900000 + 54000 * 2 - 80
    assert sb.plan_position(1, lat, lon).kind == "KEYFRAME"          # no bound session
    p = sb.peer(1); p.session_bound = True
    assert sb.plan_position(1, lat, lon).kind == "KEYFRAME"          # anchor table unknown
    p.table_hash = AH
    plan = sb.plan_position(1, lat, lon)
    assert plan.kind == "TABLE_PTR"
    rx = Receiver(ANCH)
    rx.ingest(sb.hello(), now_ms=1, peer_id=12)
    r = rx.ingest(plan.frames[0], now_ms=2, peer_id=12)
    assert r.accepted and rx.engine.state.gps[12][:2] == (lat, lon)
    assert sb.plan_position(1, 0, 0).kind == "KEYFRAME"              # far from every anchor


def test_snapshot_then_sparse_after_confirm():
    sb, rx = Switchboard(12, ANCH, FAXCAPS), Receiver(ANCH)
    sb.peer(1).session_bound = True
    a, b = img(1), bytearray(img(1))
    p1 = sb.plan_image(1, a); assert p1.kind == "SNAPSHOT" and len(p1.frames) == 61
    assert rx.ingest_plan(p1, now_ms=10, peer_id=12)[-1] == "snapshot"
    assert bytes(rx.engine.state.fax[12]) == a
    assert sb.confirm(1, rx.fb_hash(12))
    b[0] ^= 0xFF; b[595] ^= 0x0F; b = bytes(b)
    p2 = sb.plan_image(1, b)
    assert p2.kind == "SPARSE" and len(p2.frames) == 3 and p2.alternatives["SNAPSHOT"] == 61
    assert rx.ingest_plan(p2, now_ms=20, peer_id=12)[-1] == "sparse"
    assert bytes(rx.engine.state.fax[12]) == b


def test_no_sparse_without_fresh_confirmation():
    sb, rx = Switchboard(12, ANCH, FAXCAPS), Receiver(ANCH)
    sb.peer(1).session_bound = True
    rx.ingest_plan(sb.plan_image(1, img(1)), now_ms=1, peer_id=12)
    assert not sb.confirm(1, "0" * 64)                                # wrong hash
    assert sb.plan_image(1, img(2)).kind == "SNAPSHOT"
    rx.ingest_plan(sb.plan_image(1, img(2)), now_ms=2, peer_id=12)
    sb.confirm(1, rx.fb_hash(12))
    sb.plan_image(1, img(3))                                          # sparse uses the confirmation
    assert sb.plan_image(1, img(4)).kind == "SNAPSHOT"                # ...and it's single-use


def test_snapshot_heals_a_diverged_receiver():
    sb, rx = Switchboard(12, ANCH, FAXCAPS), Receiver(ANCH)
    rx.ingest(sb.hello(), now_ms=1, peer_id=12)
    rx.engine.state.fax[12] = bytearray(img(99))                      # receiver has garbage
    rx.ingest_plan(sb.plan_image(1, img(5)), now_ms=2, peer_id=12)
    assert bytes(rx.engine.state.fax[12]) == img(5)


def test_duplicate_rows_fail_closed():
    sb, rx = Switchboard(12, ANCH, FAXCAPS), Receiver(ANCH)
    plan = sb.plan_image(1, img(1))
    rx.ingest(plan.frames[0], now_ms=1, peer_id=12)
    for f in plan.frames[1:5] + plan.frames[1:2]:
        rx.ingest(f, now_ms=1, peer_id=12)
    before = bytes(rx.engine.state.fax[12])
    assert rx.end_burst(12, now_ms=2) == "dropped" and bytes(rx.engine.state.fax[12]) == before


def test_fax_from_non_fax_peer_rejected_and_rolled_back():
    rx = Receiver(ANCH)
    rx.ingest(codec.pack_hello(20, codec.CAP_GPS, AH, 0), now_ms=1, peer_id=20)
    rx.ingest(codec.pack_fax_delta(0, b"\xff" * 10), now_ms=1, peer_id=20)
    assert rx.end_burst(20, now_ms=2) == "rejected" and 20 not in rx.engine.state.fax


def test_image_validation():
    sb = Switchboard(12, ANCH, codec.CAP_GPS)
    with pytest.raises(ValueError):
        sb.plan_image(1, img(1))
    with pytest.raises(ValueError):
        Switchboard(12, ANCH, FAXCAPS).plan_image(1, b"x" * 10)
    with pytest.raises(ValueError):
        Switchboard(0, ANCH, 0)


# ---------------- exchange ----------------
def _feed(op, rx, frame, nid, t, via=None, now=1000):
    r = rx.ingest(frame, now_ms=now, peer_id=nid)
    op.observe(r, frame=frame, transport=t, via=via, now_ms=now)


def test_scores_roles_and_predictions():
    op, rx = Operator(lease_ms=45_000, near_m=2000), Receiver(ANCH)
    _feed(op, rx, codec.pack_hello(11, codec.CAP_RELAY | codec.CAP_GPS, AH, 3600), 11, "lora")
    _feed(op, rx, codec.pack_hello(11, codec.CAP_RELAY | codec.CAP_GPS, AH, 3600), 11, "udp")
    _feed(op, rx, codec.pack_hello(15, codec.CAP_GPS, AH, 60), 15, "lora", via=11)
    _feed(op, rx, codec.pack_hello(16, codec.CAP_GPS, AH, 60), 16, "lora", via=11)
    _feed(op, rx, codec.pack_keyframe(15, 339900000, -1184800000, 1), 15, "lora", via=11)
    _feed(op, rx, codec.pack_keyframe(16, 339905000, -1184805000, 1), 16, "lora", via=11)
    s = op.snapshot(1000)
    byid = {n["id"]: n for n in s["nodes"]}
    assert byid[11]["role"] == "gateway"                    # heard on IP and radio
    assert byid[11]["score"]["total"] > byid[15]["score"]["total"]
    assert 11 in s["predictions"]["single_points_of_failure"]
    assert s["predictions"]["suggested_links"][0]["kind"] == "prediction"
    assert {(p["a"], p["b"]) for p in s["predictions"]["suggested_links"]} == {(15, 16)}


def test_rejected_frames_are_not_evidence():
    op, rx = Operator(), Receiver(ANCH)
    _feed(op, rx, codec.pack_fax_delta(0, b"\x01" * 10), 33, "ble")   # no HELLO: rejected
    assert op.snapshot(1)["nodes"] == []


def test_expiry():
    op, rx = Operator(lease_ms=1000), Receiver(ANCH)
    _feed(op, rx, codec.pack_hello(11, 0, AH, 0), 11, "udp", now=0)
    assert op.snapshot(900)["nodes"][0]["at_risk"]
    assert op.expire(1000) == [11] and op.snapshot(1000)["nodes"] == []


# ---------------- crunch ----------------
FR = codec.pack_hello(7, codec.CAP_FAX, AH, 1)


def test_crunch_roundtrip_with_seize_on_signal_channel():
    sig = crunch.SignalChannel()
    assert crunch.receive(crunch.transmit(FR), sig) == FR
    assert sig.events == [{"kind": "seize"}]
    assert crunch.receive(crunch.transmit(FR, seize=False), crunch.SignalChannel()) == FR


def test_talk_off_guard_refuses_in_band_tone():
    pcm = crunch.transmit(FR, seize=False)
    tone = crunch.tone(2600, len(pcm) // 96, amplitude=6000)
    n = min(len(pcm), len(tone))
    import struct
    a = struct.unpack("<%dh" % (n // 2), pcm[:n]); b = struct.unpack("<%dh" % (n // 2), tone[:n])
    mixed = struct.pack("<%dh" % (n // 2), *(max(-32768, min(32767, x + y)) for x, y in zip(a, b))) + pcm[n:]
    with pytest.raises(ValueError, match="talk-off"):
        crunch.receive(mixed)


def test_clean_fsk_is_not_talk_off():
    assert not crunch.talk_off(crunch.transmit(FR, seize=False))


def test_signal_channel_vocabulary_is_closed():
    with pytest.raises(ValueError):
        crunch.SignalChannel().post("admit_peer")


# ---------------- bluetooth fax ----------------
def test_advert_fits_and_parses():
    a = btfax.advert(FR, 1, 2)
    assert len(a) <= 31 and btfax.parse_advert(a) == (1, 2, FR)
    bad = bytearray(a); bad[-3] ^= 1
    assert btfax.parse_advert(bytes(bad)) is None
    for junk in (b"", b"\x00", b"\xff" * 31, bytes(31)):
        assert btfax.parse_advert(junk) is None


@pytest.mark.parametrize("loss", [0.0, 0.3, 0.6])
def test_carousel_self_hydrates_under_loss(loss):
    r = btfax.simulate(img(7), ANCH, loss=loss, seed=3)
    assert r["complete"] and r["image_ok"]


# ---------------- scout ----------------
def test_scout_binding_and_fax():
    sc = Scout(ANCH)
    sb = Switchboard(12, ANCH, FAXCAPS)
    for f in sb.plan_image(0, img(4)).frames:
        sc.ingest(f, transport="ble", addr="aa:bb", now_ms=5)
    sc.end_burst(12, now_ms=6)
    s = sc.snapshot(now_ms=7)
    assert s["fax"]["12"] == img(4).hex() and s["nodes"][0]["id"] == 12


def _free():
    s = socket.socket(); s.bind(("127.0.0.1", 0)); p = s.getsockname()[1]; s.close(); return p


def test_scout_http_readonly_and_origin_checked():
    port, up = _free(), _free()
    p = subprocess.Popen([sys.executable, "-m", "bluebox.scout", "--http-port", str(port),
                          "--udp-port", str(up), "--demo"], cwd=ROOT, stdout=subprocess.PIPE,
                         stderr=subprocess.PIPE, text=True)
    try:
        time.sleep(3)
        base = f"http://127.0.0.1:{port}"
        s = json.loads(urllib.request.urlopen(base + "/api/topology", timeout=5).read())
        assert s["simulated"] is True and s["schema"] == "bluebox.topology/1" and s["nodes"]
        assert b"BlueBox Exchange" in urllib.request.urlopen(base + "/", timeout=5).read()
        for req, code in (
            (urllib.request.Request(base + "/api/topology", method="POST", data=b"{}"), 405),
            (urllib.request.Request(base + "/api/topology", headers={"Origin": "http://evil.example"}), 403),
            (urllib.request.Request(base + "/api/topology", headers={"Host": "evil.example"}), 403),
            (urllib.request.Request(base + "/api/topology?x=1"), 403),
        ):
            with pytest.raises(urllib.error.HTTPError) as e:
                urllib.request.urlopen(req, timeout=5)
            assert e.value.code == code
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        sock.sendto(codec.pack_hello(77, codec.CAP_GPS, AH, 9), ("127.0.0.1", up))
        time.sleep(0.5)
        s = json.loads(urllib.request.urlopen(base + "/api/topology", timeout=5).read())
        assert 77 in [n["id"] for n in s["nodes"]]
    finally:
        p.terminate(); p.wait(5)


@pytest.mark.parametrize("flag", ["--http-host", "--udp-host"])
def test_scout_refuses_every_interface(flag):
    r = subprocess.run([sys.executable, "-m", "bluebox.scout", flag, "0.0.0.0"], cwd=ROOT,
                       capture_output=True, text=True, timeout=10)
    assert r.returncode != 0 and "Refusing" in r.stderr
