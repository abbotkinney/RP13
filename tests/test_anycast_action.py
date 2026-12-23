import json
import unittest
from pathlib import Path

import rp13_codec as codec
from rp13_state_engine import ApplyResult, StateEngine


ROOT = Path(__file__).resolve().parents[1]
VECTORS = json.loads((ROOT / "vectors_anycast_0x22.json").read_text(encoding="utf-8"))


class AnycastActionTests(unittest.TestCase):
    def build_engine(self, profile="anycast-action-v1", services=(0xFF01,)):
        engine = StateEngine(codec.pack_anchor(340000000, -1184000000))
        engine.register_template(1, actions={1}, action_profiles={1: profile})
        for service_id in services:
            engine.register_anycast_service(service_id)
        opened = codec.pack_web_open(1, 1, 100, 0, 0, "gateway")
        self.assertEqual(engine.apply_frame(opened, 1000, 100).reason, ApplyResult.APPLIED)
        return engine

    def test_shared_vectors(self):
        for vector in VECTORS["vectors"]:
            with self.subTest(vector=vector["name"]):
                profile = vector["action_profile"]
                services = tuple(int(item, 16) for item in vector.get("registered_services", []))
                engine = self.build_engine(profile, services)
                frame = bytes.fromhex(vector["frame_hex"])
                result = engine.apply_frame(frame, 1001, vector.get("expected_sender_id", 10))
                self.assertEqual(result.reason.value, vector["expected_result"])
                if "expected_anycast_dst" in vector:
                    self.assertEqual(result.value["anycast_dst_id"], int(vector["expected_anycast_dst"], 16))
                    self.assertEqual(result.value["sender_id"], vector["expected_sender_id"])
                    self.assertEqual(result.value["sub_arg"].hex(), vector["expected_sub_arg_hex"])
                if "expected_opaque_arg_hex" in vector:
                    self.assertEqual(result.value["args"].hex(), vector["expected_opaque_arg_hex"])

    def test_authenticated_sender_must_match_frame_sender(self):
        engine = self.build_engine()
        frame = bytes.fromhex("220101000aff01776561746800")
        result = engine.apply_frame(frame, 1001, 11)
        self.assertEqual(result.reason, ApplyResult.DROP_BAD_ID)

    def test_anycast_action_does_not_mutate_peer_or_page_state(self):
        engine = self.build_engine()
        before = engine.state_digest()
        frame = bytes.fromhex("220101000aff01776561746800")
        result = engine.apply_frame(frame, 1001, 10)
        self.assertEqual(result.reason, ApplyResult.APPLIED)
        self.assertEqual(engine.state_digest(), before)


if __name__ == "__main__":
    unittest.main()
