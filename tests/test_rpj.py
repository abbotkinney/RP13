import base64
import unittest

import rp13_codec as codec
import rp13_rpj
from rp13_state_engine import StateEngine


class RPJTests(unittest.TestCase):
    def setUp(self):
        self.key = b"k" * 32
        self.frame = codec.pack_hello(7, 0, 0, 1)

    def test_signed_round_trip(self):
        payload = rp13_rpj.sign_envelope(
            timestamp=1000, node_id=7, frames=[self.frame], key=self.key,
            expires_at=1100, correlation_id="test-1",
        )
        env = rp13_rpj.validate_envelope(
            payload, now_s=1001, keyring={7: self.key},
        )
        self.assertEqual(env.frames, (self.frame,))
        self.assertEqual(env.node_id, 7)
        self.assertTrue(env.signed)
        self.assertEqual(env.correlation_id, "test-1")


    def test_signed_mnp_packet_round_trip_and_apply_preserves_bridge(self):
        packet = codec.append_mnp_bridge(
            self.frame, verb=codec.MNP_PRESENCE, polarity=1, context=3
        )
        payload = rp13_rpj.sign_envelope(
            timestamp=1000, node_id=7, frames=[packet], key=self.key,
        )
        env = rp13_rpj.validate_envelope(
            payload, now_s=1000, keyring={7: self.key},
        )
        self.assertEqual(env.frames, (packet,))
        engine = StateEngine(codec.pack_anchor(339872400, -1184491600))
        result = rp13_rpj.apply_envelope(env, engine, now_ms=1000)
        self.assertEqual(result[0]["r"], "APPLIED")
        self.assertEqual(result[0]["mnp"], {
            "bridge": packet[13], "verb": codec.MNP_PRESENCE,
            "polarity": 1, "context": 3,
        })

    def test_signature_detects_frame_tampering(self):
        payload = rp13_rpj.sign_envelope(
            timestamp=1000, node_id=7, frames=[self.frame], key=self.key,
        )
        payload["f"][0] = base64.b64encode(codec.pack_hello(8, 0, 0, 1)).decode()
        with self.assertRaises(rp13_rpj.RPJError):
            rp13_rpj.validate_envelope(payload, now_s=1000, keyring={7: self.key})

    def test_expiry_is_checked(self):
        payload = rp13_rpj.sign_envelope(
            timestamp=1000, node_id=7, frames=[self.frame], key=self.key,
            expires_at=1001,
        )
        with self.assertRaises(rp13_rpj.RPJError) as ctx:
            rp13_rpj.validate_envelope(payload, now_s=1001, keyring={7: self.key})
        self.assertEqual(ctx.exception.status, 410)

    def test_declared_node_must_match_frame_origin(self):
        payload = rp13_rpj.sign_envelope(
            timestamp=1000, node_id=7, frames=[self.frame], key=self.key,
        )
        payload["n"] = 8
        with self.assertRaises(rp13_rpj.RPJError):
            rp13_rpj.validate_envelope(payload, now_s=1000, keyring={7: self.key})

    def test_service_routing_not_in_current_wire_layout(self):
        payload = {"rpj": 1, "ts": 1000,
                   "f": [base64.b64encode(self.frame).decode()], "s": 65281}
        with self.assertRaises(rp13_rpj.RPJError):
            rp13_rpj.validate_envelope(payload, now_s=1000, require_signature=False)

    def test_duplicate_cache(self):
        cache = rp13_rpj.IdempotencyCache(ttl_s=10, capacity=2)
        self.assertFalse(cache.seen_or_add("a", now=0))
        self.assertTrue(cache.seen_or_add("a", now=1))
        self.assertFalse(cache.seen_or_add("a", now=11))


if __name__ == "__main__":
    unittest.main()
