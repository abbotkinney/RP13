import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ANDROID_PYTHON = ROOT / "android" / "app" / "src" / "main" / "python"
sys.path.insert(0, str(ANDROID_PYTHON))
sys.path.insert(0, str(ROOT))

import lweb_android_host as host
import rp13_codec as codec


class AndroidRP13MapHostTests(unittest.TestCase):
    def tearDown(self):
        if host._library is not None:
            host._library.close()
        host._library = None
        host._resource_engine = None
        host._rp13_engine = None
        host._map_runtime = None

    def test_real_rp13_engine_events_project_into_map_snapshot(self):
        with tempfile.TemporaryDirectory() as tmp:
            host._open_engine(tmp)
            engine = host._rp13_engine
            hello = codec.pack_hello(7, 0, engine.anchor_hash, 1)
            keyframe = codec.pack_keyframe(7, 339872400, -1184491600, 1)

            accepted_hello = host._map_runtime.process_frame(
                hello, now_ms=1000, peer_context=7
            )
            accepted_keyframe = host._map_runtime.process_frame(
                keyframe, now_ms=1010, peer_context=7
            )

            self.assertTrue(accepted_hello.engine_result.accepted)
            self.assertTrue(accepted_keyframe.engine_result.accepted)
            snapshot = host._map_runtime.snapshot()
            node = next(item for item in snapshot["nodes"] if item["id"] == "rp13:7")
            self.assertAlmostEqual(node["lat"], 33.98724)
            self.assertAlmostEqual(node["lon"], -118.44916)
            self.assertEqual(node["authorization"], "not-authorized")
            self.assertIn("local:" + str(host._local_node_id), [item["id"] for item in snapshot["nodes"]])
            hello = codec.pack_hello(host._local_node_id, 0, engine.anchor_hash, 0)
            self.assertEqual(len(hello), 13)
            self.assertEqual(codec.decode(hello)["node_id"], host._local_node_id)
            self.assertEqual(snapshot["mnp"]["enabled"], False)

    def test_rejected_frame_does_not_create_map_node(self):
        with tempfile.TemporaryDirectory() as tmp:
            host._open_engine(tmp)
            result = host._map_runtime.process_frame(bytes(12), now_ms=1000)
            self.assertFalse(result.engine_result.accepted)
            self.assertFalse(any(item["id"].startswith("rp13:") for item in host._map_runtime.snapshot()["nodes"]))


if __name__ == "__main__":
    unittest.main()
