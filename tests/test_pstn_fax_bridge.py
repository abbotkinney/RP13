import hashlib
import unittest

import rp13_codec as codec
from rp13_engine import UnifiedRP13Engine
from lweb_resource_engine import LWebResourceEngine, ResolvePolicy, ResolveStatus
from lweb_map_runtime import LWebMapRuntime
from lweb_pstn_bridge import PSTNBridgeError, PSTNFaxBridgeAdapter


class PSTNFaxBridgeTests(unittest.TestCase):
    def setUp(self):
        self.engine = UnifiedRP13Engine(codec.pack_anchor(339872400, -1184491600))
        self.resources = LWebResourceEngine(max_resource_bytes=4096)
        self.resources.register_namespace("field-relay.local", allow_unsigned=True)
        self.runtime = LWebMapRuntime(self.engine, self.resources)
        self.adapter = PSTNFaxBridgeAdapter(
            self.runtime,
            callback_verifier=lambda node, response, context: (
                node == 42 and response == "challenge-ok" and context == "trusted-modem-session"
            ),
            dnis_authorizer=lambda dnis, context: context == {"trunk": "trusted"},
        )
        self.baseline = bytes(600)
        self.adapter.register_callback_peer(42, "+12135550142", self.baseline)

    def test_ring_cadence_routes_envelope_patterns(self):
        self.assertEqual(self.adapter.classify_ring_cadence([2000, 4000]), "WAKE_FAX_CUSTODY")
        self.assertEqual(self.adapter.classify_ring_cadence([800, 400, 800]), "WAKE_GHOST_SDR_RENDEZVOUS")
        self.assertEqual(self.adapter.classify_ring_cadence([400, 400, 400, 400, 400]), "WAKE_BASELINE_RESYNC")
        self.assertEqual(self.adapter.classify_ring_cadence([1000, 1000]), "IGNORE_UNKNOWN_CADENCE")

    def test_callback_uses_registered_number_and_requires_challenge(self):
        self.assertEqual(self.adapter.callback_target(42), "+12135550142")
        with self.assertRaises(PermissionError):
            self.adapter.callback_target(99)
        with self.assertRaises(PermissionError):
            self.adapter.authenticate_callback_session(42, "spoofed", "trusted-modem-session")
        self.assertEqual(self.adapter.authenticate_callback_session(
            42, "challenge-ok", "trusted-modem-session"), 42)

    def test_unknown_peer_cannot_submit_frames(self):
        with self.assertRaises(PermissionError):
            self.adapter.process_authenticated_session(
                authenticated_node_id=99, frames=[], now_ms=1, now_s=1
            )

    def test_fax_reconstruction_receipt_and_sep_pull(self):
        body = b"FREQ=915.125MHz;SF=9;WINDOW=0200Z"
        self.resources.publish_local(
            name="lweb://field-relay.local/schedule/next-hop",
            body=body, revision=1, issued_at=1, publisher="relay-1",
        )
        self.adapter.register_sep_mailbox("01", "lweb://field-relay.local/schedule/next-hop")
        frames = [
            codec.pack_hello(42, 0x0016, self.engine.anchor_hash, 120),
            codec.pack_fax_delta(0, b"\xff" * 10),
            codec.pack_fax_delta(59, b"\xaa" * 10),
        ]
        result = self.adapter.process_authenticated_session(
            authenticated_node_id=42, frames=frames, now_ms=105000,
            sep_digits="01", now_s=105,
            resource_policy=ResolvePolicy(allow_unverified=True),
        )
        self.assertEqual(result.accepted_frames, 3)
        self.assertEqual(result.row_ids, (0, 59))
        expected = bytearray(600)
        expected[0:10] = b"\xff" * 10
        expected[590:600] = b"\xaa" * 10
        self.assertEqual(result.reconstructed_cid, hashlib.sha256(expected).hexdigest())
        self.assertEqual(result.receipt["verification"], "LOCAL_SHA256_CONTENT_ID_ONLY")
        self.assertIsNone(result.receipt["signature"])
        self.assertEqual(result.poll_response.status, ResolveStatus.FOUND_LOCAL_CURRENT)
        self.assertEqual(result.poll_response.body, body)
        self.assertEqual(self.runtime.snapshot()["nodes"][0]["id"], "rp13:42")

    def test_sep_pwd_is_verified_separately_from_mailbox_selection(self):
        self.resources.publish_local(
            name="lweb://field-relay.local/private/data", body=b"SECRET",
            revision=1, issued_at=1, publisher="relay-1",
        )
        self.adapter.register_sep_mailbox(
            "1234", "lweb://field-relay.local/private/data",
            password_verifier=lambda pwd, ctx: pwd == "correct" and ctx == "trusted",
        )
        denied = self.adapter.resolve_sep("1234", pwd="wrong", session_context="trusted",
            now_s=2, policy=ResolvePolicy(allow_unverified=True))
        self.assertEqual(denied.status, ResolveStatus.UNAUTHORIZED)
        allowed = self.adapter.resolve_sep("1234", pwd="correct", session_context="trusted",
            now_s=2, policy=ResolvePolicy(allow_unverified=True))
        self.assertEqual(allowed.body, b"SECRET")

    def test_missing_sep_mailbox_does_not_guess_a_resource(self):
        result = self.adapter.resolve_sep("999", now_s=2)
        self.assertEqual(result.status, ResolveStatus.NOT_FOUND)

    def test_dnis_action_requires_authorized_trunk_and_registered_route(self):
        self.engine.register_template(1, slots={1}, actions={7})
        self.runtime.process_frame(codec.pack_hello(42, 0, self.engine.anchor_hash, 1),
                                   now_ms=1000, peer_context=42)
        self.runtime.process_frame(codec.pack_web_open(1, 1, 42, 0, 0, "home"),
                                   now_ms=1010, peer_context=42)
        self.adapter.register_dnis_action("12135550100", page_id=1, button_id=7, sender_id=42)
        with self.assertRaises(PermissionError):
            self.adapter.dispatch_dnis("12135550100", trunk_context={"trunk": "untrusted"}, now_ms=1020)
        event = self.adapter.dispatch_dnis("12135550100", trunk_context={"trunk": "trusted"}, now_ms=1020)
        self.assertTrue(event.engine_result.accepted)
        self.assertEqual(event.engine_result.outcome.value["action_id"], 7)

    def test_rejects_identity_mismatch_duplicate_rows_and_invalid_row(self):
        hello = codec.pack_hello(43, 0, self.engine.anchor_hash, 1)
        with self.assertRaises(PermissionError):
            self.adapter.process_authenticated_session(
                authenticated_node_id=42, frames=[hello], now_ms=1, now_s=1
            )
        with self.assertRaises(PSTNBridgeError):
            self.adapter.process_authenticated_session(
                authenticated_node_id=42,
                frames=[codec.pack_hello(42, 0, self.engine.anchor_hash, 1),
                        codec.pack_fax_delta(4, bytes(10)), codec.pack_fax_delta(4, bytes(10))],
                now_ms=2, now_s=1,
            )
        with self.assertRaises(PSTNBridgeError):
            self.adapter.process_authenticated_session(
                authenticated_node_id=42,
                frames=[codec.pack_hello(42, 0, self.engine.anchor_hash, 1),
                        codec.encode(codec.OP_FAX_DELTA, (60).to_bytes(2, "big") + bytes(10))],
                now_ms=3, now_s=1,
            )

    def test_strict_resource_policy_denies_unsigned_content_by_default(self):
        self.resources.publish_local(
            name="lweb://field-relay.local/unsigned", body=b"X",
            revision=1, issued_at=1, publisher="relay-1",
        )
        self.adapter.register_sep_mailbox("7", "lweb://field-relay.local/unsigned")
        result = self.adapter.resolve_sep("7", now_s=2)
        self.assertEqual(result.status, ResolveStatus.UNTRUSTED_PUBLISHER)


if __name__ == "__main__":
    unittest.main()
