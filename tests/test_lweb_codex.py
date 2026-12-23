import json, os, pathlib, sys, unittest, tempfile
HERE = pathlib.Path(__file__).resolve().parents[1] / "codex"
ROOT = HERE.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(HERE))
if os.environ.get("RP13_DIR"):
    sys.path.insert(0, os.environ["RP13_DIR"])
import codex

V = json.loads((HERE / "codex_vectors.json").read_text())


class CodexVectors(unittest.TestCase):
    def test_digest_matches_vectors(self):
        self.assertEqual(codex.digest(), V["digest"])

    def test_every_vector_decodes_the_same(self):
        for c in V["cases"]:
            d = codex.decode(bytes.fromhex(c["hex"]))
            self.assertEqual([[i.profile, i.payload.hex()] for i in d.items], c["items"], c["name"])
            self.assertEqual(d.error, c["error"], c["name"])
            self.assertEqual(d.offset, c["offset"], c["name"])

    def test_good_vectors_reencode_byte_for_byte(self):
        for c in V["cases"]:
            if c["error"] is None:
                items = [(p, bytes.fromhex(h)) for p, h in c["items"]]
                raw = bytes.fromhex(c["hex"])
                pad = len(raw) if raw.endswith(b"\x00") else None
                self.assertEqual(codex.encode(items, pad_to=pad), raw, c["name"])

    def test_encode_refuses_wrong_lengths(self):
        with self.assertRaises(ValueError):
            codex.encode([("rp13-v1", bytes(12))])
        with self.assertRaises(ValueError):
            codex.encode([("pad", b"")])
        with self.assertRaises(ValueError):
            codex.encode([("rp13e", bytes(41))])
        with self.assertRaises(ValueError):
            codex.encode([("rp13e", bytes(44))])
        for size in (42, 43):
            batch = codex.encode([("rp13e", bytes(size))])
            self.assertEqual(len(codex.decode(batch).items[0].payload), size)


try:
    import rp13_codec as c
    from rp13_engine import UnifiedRP13Engine, PROFILE_RP13E
    from rp13_protected_profile import RP13EAdapter, SQLiteReplayStore, seal_frame
    from rp13_protected_types import ProtectedSession
    from lweb_map_runtime import LWebMapRuntime
    HAVE_RP13 = True
except ImportError:
    HAVE_RP13 = False


@unittest.skipUnless(HAVE_RP13, "set RP13_DIR to an RP13 checkout for engine integration")
class CodexIntoRP13Engine(unittest.TestCase):
    def setUp(self):
        self.engine = UnifiedRP13Engine(c.pack_anchor(339872400, -1184491600))
        self.rt = LWebMapRuntime(self.engine)

    def test_rp13_frames_reach_the_engine_under_the_named_profile(self):
        b = codex.encode([("rp13-v1", c.pack_hello(42, c.CAP_FAX, 0, 1)),
                          ("rp13-v1", c.pack_keyframe(42, 339872400, -1184491600, 2))])
        out = codex.dispatch(self.rt, b, now_ms=1000)
        self.assertIsNone(out["error"])
        self.assertEqual([r["reason"] for r in out["results"]], ["APPLIED", "APPLIED"])

    def test_rejected_mnp_bundle_is_not_reported_as_accepted(self):
        bad = json.dumps({"schema": "wrong.schema", "version": 9}).encode()
        batch = codex.encode([("mnp/1", bad)])
        out = codex.dispatch(self.rt, batch, now_ms=1000)
        self.assertFalse(out["results"][0]["accepted"])
        self.assertNotEqual(out["results"][0]["reason"], "imported")

    def test_transport_bound_codex_frame_uses_the_shared_scout_ingress(self):
        hello = c.pack_hello(42, c.CAP_FAX, 0, 1)
        batch = codex.encode([("rp13-v1", hello)])
        out = codex.dispatch(self.rt, batch, now_ms=1000, transport="udp",
                             endpoint=("127.0.0.1", 9150), via=0)
        self.assertTrue(out["results"][0]["accepted"])
        self.assertIn("bluebox-heard:0:42:udp", self.rt.links)

    def test_rp13e_goes_to_the_protected_adapter_slot_never_v1(self):
        b = codex.encode([("rp13e", bytes(42))])
        out = codex.dispatch(self.rt, b, now_ms=1000)
        self.assertEqual(out["results"][0]["reason"], "protected_profile_not_installed")

    def test_rp13e_accepted_by_real_authenticated_adapter(self):
        key = bytes.fromhex("22" * 32)
        sender = ProtectedSession(peer_id=1, local_id=42, key=key, key_epoch=1)
        receiver = ProtectedSession(peer_id=42, local_id=1, key=key, key_epoch=1)
        inner = c.pack_hello(42, c.CAP_FAX, 0, 1)
        with tempfile.TemporaryDirectory() as tmp:
            adapter = RP13EAdapter(SQLiteReplayStore(pathlib.Path(tmp) / "replay.sqlite3"))
            self.engine.register_protected_profile(PROFILE_RP13E, adapter)
            protected = seal_frame(inner, sender, 1)
            batch = codex.encode([("rp13e", protected)])
            out = codex.dispatch(self.rt, batch, now_ms=1000, peer_context=receiver)
        self.assertEqual(out["results"][0], {"profile": "rp13e", "accepted": True, "reason": "APPLIED"})

    def test_mnp_bundle_lands_in_the_shared_topology(self):
        bundle = {"schema": "lweb.mnp/1", "version": 1, "nodes": [{"id": "venice-1", "lat": 33.99, "lon": -118.47}]}
        b = codex.encode([("mnp/1", json.dumps(bundle).encode())])
        out = codex.dispatch(self.rt, b, now_ms=1000)
        self.assertEqual(out["results"][0]["reason"], "imported")
        self.assertIn("mnp:venice-1", self.rt.nodes)

    def test_a_whole_fax_image_rides_in_a_few_radio_packets(self):
        img = bytes((i * 37 + 11) & 255 for i in range(600))
        frames = [c.pack_hello(7, c.CAP_FAX, 0, 1)] + [c.pack_fax_delta(r, img[r * 10:r * 10 + 10]) for r in range(60)]
        per = (233 - 1) // 14          # Meshtastic private-port payload ~233 bytes, 14 bytes per item
        packets = [codex.encode([("rp13-v1", f) for f in frames[i:i + per]]) for i in range(0, len(frames), per)]
        self.assertTrue(all(len(p) <= 233 for p in packets))
        self.assertEqual(len(packets), 4)
        for p in packets:
            out = codex.dispatch(self.rt, p, now_ms=1000, peer_context=7)
            self.assertTrue(all(r["accepted"] for r in out["results"]), out)
        fb = next(x for x in self.engine.snapshot()["framebuffer"] if x["node_id"] == 7)
        self.assertEqual(fb["hex"], img.hex())


if __name__ == "__main__":
    unittest.main()
