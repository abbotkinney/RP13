import unittest

import rp13_codec as codec
from rp13_engine import (
    PROFILE_RP13E,
    PROFILE_RP13_V1,
    UnifiedRP13Engine,
)
from rp13_protected_profile import ProtectedSession


class UnifiedEngineTests(unittest.TestCase):
    def setUp(self):
        self.anchors = codec.pack_anchor(339872400, -1184491600)
        self.engine = UnifiedRP13Engine(self.anchors)
        self.engine.register_template(1, slots={1, 2}, actions={1})

    def test_v1_hello_web_open_and_patch_share_one_state(self):
        hello = codec.pack_hello(7, 0x000F, self.engine.anchor_hash, 1)
        opened = codec.pack_web_open(1, 1, 7, 0, 0, "home")
        patch = codec.pack_web_patch_ex(7, 1, 2, "VENICE")

        self.assertEqual(len(hello), 13)
        self.assertTrue(self.engine.process_frame(
            hello, now_ms=1000, peer_context={"node_id": 7}
        ).accepted)
        self.assertTrue(self.engine.process_frame(
            opened, now_ms=1010, peer_context={"node_id": 7}
        ).accepted)
        result = self.engine.process_frame(
            patch, now_ms=1020, peer_context={"node_id": 7}
        )
        self.assertTrue(result.accepted)
        self.assertEqual(result.reason, "APPLIED")
        self.assertEqual(
            self.engine.snapshot()["web_directory"][0]["slots"]["2"], "VENICE"
        )

    def test_table_pointer_uses_advertised_local_table_hash(self):
        hello = codec.pack_hello(7, 0, self.engine.anchor_hash, 1)
        ptr = codec.pack_table_ptr(0, 12, -8, 9)
        self.engine.process_frame(hello, now_ms=1000, peer_context=7)
        result = self.engine.process_frame(ptr, now_ms=1010, peer_context=7)
        self.assertTrue(result.accepted)
        self.assertEqual(result.outcome.value, (339872392, -1184491588, 9))

    def test_table_pointer_rejects_mismatched_table(self):
        hello = codec.pack_hello(7, 0, self.engine.anchor_hash ^ 1, 1)
        ptr = codec.pack_table_ptr(0, 0, 0, 9)
        self.engine.process_frame(hello, now_ms=1000, peer_context=7)
        result = self.engine.process_frame(ptr, now_ms=1010, peer_context=7)
        self.assertFalse(result.accepted)
        self.assertEqual(result.reason, "DROP_PREREQ_MISMATCH")

    def test_v1_rejects_wrong_lengths_and_reserved_versions(self):
        for frame in (bytes(12), bytes(15), bytes(19), bytes([0x40]) + bytes(12)):
            result = self.engine.process_frame(frame, now_ms=1000)
            self.assertFalse(result.accepted)


    def test_14_byte_packet_preserves_rp13_and_exposes_mnp_bridge(self):
        base = codec.pack_hello(7, 0x000F, self.engine.anchor_hash, 1)
        packet = codec.append_mnp_bridge(
            base, verb=codec.MNP_PRESENCE, polarity=1, context=5
        )
        self.assertEqual(len(base), 13)
        self.assertEqual(len(packet), 14)
        self.assertEqual(packet[:13], base)
        decoded = codec.decode_mnp(packet)
        self.assertEqual(decoded["mnp_verb"], codec.MNP_PRESENCE)
        self.assertEqual(decoded["mnp_polarity"], 1)
        self.assertEqual(decoded["mnp_context"], 5)
        result = self.engine.process_frame(
            packet, now_ms=1000, peer_context={"node_id": 7}
        )
        self.assertTrue(result.accepted)
        self.assertEqual(result.mnp, {
            "bridge": packet[13], "verb": codec.MNP_PRESENCE,
            "polarity": 1, "context": 5, "authenticated": False
        })

    def test_mnp_byte_rejects_invalid_base_and_wrong_length(self):
        with self.assertRaises(ValueError):
            codec.append_mnp_bridge(bytes(12))
        with self.assertRaises(ValueError):
            codec.decode_mnp(bytes(13))
        self.assertIsNone(codec.decode_mnp(bytes(14), strict=False))

    def test_protected_profile_is_explicit_and_never_falls_back(self):
        frame = bytes([0xE1]) + bytes(41)
        session = ProtectedSession(
            peer_id=7, local_id=8, key=bytes.fromhex("11" * 32), key_epoch=1
        )
        result = self.engine.process_frame(
            frame, now_ms=1000, peer_context=session, profile=PROFILE_RP13E
        )
        self.assertFalse(result.accepted)
        self.assertEqual(result.reason, "protected_profile_not_installed")

        class RejectingAdapter:
            def verify_and_admit(self, raw, peer_context):
                raise ValueError("authentication failed")

        self.engine.register_protected_profile(PROFILE_RP13E, RejectingAdapter())
        result = self.engine.process_frame(
            frame, now_ms=1000, peer_context=session, profile=PROFILE_RP13E
        )
        self.assertFalse(result.accepted)
        self.assertEqual(result.reason, "protected_profile_rejected")

    def test_peer_minimum_profile_prevents_downgrade(self):
        self.engine.require_profile(7, PROFILE_RP13E)
        result = self.engine.process_frame(
            codec.pack_hello(7, 0, self.engine.anchor_hash, 1),
            now_ms=1000,
            peer_context=7,
            profile=PROFILE_RP13_V1,
        )
        self.assertFalse(result.accepted)
        self.assertEqual(result.reason, "profile_below_peer_minimum")

    def test_v1_downgrade_floor_uses_claimed_identity_when_context_missing(self):
        self.engine.require_profile(7, PROFILE_RP13E)
        hello = codec.pack_hello(7, 0, self.engine.anchor_hash, 1)
        result = self.engine.process_frame(hello, now_ms=1000)
        self.assertFalse(result.accepted)
        self.assertEqual(result.reason, "profile_below_peer_minimum")

    def test_v1_claimed_identity_must_match_transport_context(self):
        hello = codec.pack_hello(7, 0, self.engine.anchor_hash, 1)
        result = self.engine.process_frame(
            hello, now_ms=1000, peer_context={"node_id": 8}
        )
        self.assertFalse(result.accepted)
        self.assertEqual(result.reason, "v1_sender_identity_mismatch")

    def test_unknown_profile_is_rejected(self):
        result = self.engine.process_frame(
            bytes(13), now_ms=1000, profile="rp13-experimental"
        )
        self.assertFalse(result.accepted)
        self.assertEqual(result.reason, "unknown_profile")


if __name__ == "__main__":
    unittest.main()
