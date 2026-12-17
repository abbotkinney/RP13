import json
import unittest
from pathlib import Path

import rp13_codec as c
from rp13_state_engine import ApplyResult, StateEngine


class StateEngineAdmissionTests(unittest.TestCase):
    def setUp(self):
        self.now = 1000
        self.engine = StateEngine(c.pack_anchor(340000000, -1184000000),
                                  peer_lease_ms=100, page_lease_ms=200)
        self.engine.register_template(1, slots={1, 2}, actions={1})

    def apply_(self, frame, peer_id=None):
        return self.engine.apply(frame, self.now, peer_id=peer_id)

    def test_all_rejections_use_seven_canonical_outcomes(self):
        allowed = {item.value for item in ApplyResult}
        self.assertEqual(allowed, {
            "APPLIED", "DROP_MALFORMED", "DROP_BAD_ID", "DROP_AMBIGUOUS_HOST",
            "DROP_PREREQ_MISMATCH", "DROP_OUT_OF_BOUNDS", "DROP_EXPIRED_LEASE"
        })

    def test_frame_validation_precedes_state_expiry(self):
        self.apply_(c.pack_hello(7, 0, self.engine.anchor_hash, 1))
        self.now += 101
        result = self.engine.apply(b"bad", self.now, peer_id=7)
        self.assertEqual(result.reason, ApplyResult.DROP_MALFORMED)

    def test_zero_and_reserved_ids_and_web_identifiers(self):
        for node in (0, 0xFFFF):
            frame = bytes([c.OP_HELLO]) + node.to_bytes(2, "big") + bytes(10)
            self.assertEqual(self.apply_(frame).reason, ApplyResult.DROP_BAD_ID)
        self.assertEqual(self.apply_(c.pack_web_patch(0, 1, 0, "x")).reason,
                         ApplyResult.DROP_BAD_ID)
        self.assertEqual(self.apply_(c.pack_web_patch(1, 0, 0, "x")).reason,
                         ApplyResult.DROP_BAD_ID)

    def test_table_hash_zero_and_mismatch_are_prerequisite_failures(self):
        self.apply_(c.pack_hello(7, 0, 0, 1))
        self.assertEqual(self.apply_(c.pack_table_ptr(0, 0, 0, 1), 7).reason,
                         ApplyResult.DROP_PREREQ_MISMATCH)
        self.apply_(c.pack_hello(7, 0, self.engine.anchor_hash ^ 1, 2))
        self.assertEqual(self.apply_(c.pack_table_ptr(0, 0, 0, 1), 7).reason,
                         ApplyResult.DROP_PREREQ_MISMATCH)

    def test_anchor_index_equal_to_table_length_is_out_of_bounds(self):
        self.apply_(c.pack_hello(7, 0, self.engine.anchor_hash, 1))
        self.assertEqual(self.apply_(c.pack_table_ptr(1, 0, 0, 1), 7).reason,
                         ApplyResult.DROP_OUT_OF_BOUNDS)

    def test_table_ptr_after_peer_ttl_is_expired_and_does_not_renew(self):
        self.apply_(c.pack_hello(7, 0, self.engine.anchor_hash, 1))
        expiry = self.engine.peers[7].expires_at_ms
        self.now = expiry
        self.assertEqual(self.apply_(c.pack_table_ptr(0, 0, 0, 1), 7).reason,
                         ApplyResult.DROP_EXPIRED_LEASE)
        self.assertNotIn(7, self.engine.peers)

    def test_table_ptr_does_not_renew_peer_lease(self):
        self.apply_(c.pack_hello(7, 0, self.engine.anchor_hash, 1))
        expiry = self.engine.peers[7].expires_at_ms
        self.now += 10
        result = self.engine.apply_frame(
            c.pack_table_ptr(0, 0, 0, 1), self.now, peer_ctx={"node_id": 7}
        )
        self.assertEqual(result.reason, ApplyResult.APPLIED)
        self.assertEqual(self.engine.peers[7].expires_at_ms, expiry)

    def test_legacy_patch_collision_is_ambiguous(self):
        self.apply_(c.pack_web_open(1, 1, 7, 0, 0, "node7"))
        self.apply_(c.pack_web_open(1, 1, 42, 0, 0, "node42"))
        self.assertEqual(self.apply_(c.pack_web_patch(1, 1, 0, "x")).reason,
                         ApplyResult.DROP_AMBIGUOUS_HOST)

    def test_expired_legacy_patch_host_is_purged_before_count(self):
        self.apply_(c.pack_web_open(1, 1, 7, 0, 0, "node7"))
        self.apply_(c.pack_web_open(1, 1, 42, 0, 0, "node42"))
        self.now += 201
        self.assertEqual(self.apply_(c.pack_web_patch(1, 1, 0, "x")).reason,
                         ApplyResult.DROP_AMBIGUOUS_HOST)

    def test_patch_ex_updates_exact_host_and_renews_page_lease(self):
        self.apply_(c.pack_web_open(1, 1, 7, 0, 0, "node7"))
        self.apply_(c.pack_web_open(1, 1, 42, 0, 0, "node42"))
        old_expiry = self.engine.pages[(42, 1)].expires_at_ms
        self.now += 10
        result = self.apply_(c.pack_web_patch_ex(42, 1, 2, "VENICE"))
        self.assertEqual(result.reason, ApplyResult.APPLIED)
        self.assertEqual(self.engine.pages[(42, 1)].slots[2], "VENICE")
        self.assertNotIn(2, self.engine.pages[(7, 1)].slots)
        self.assertGreater(self.engine.pages[(42, 1)].expires_at_ms, old_expiry)

    def test_legacy_patch_does_not_renew_page_lease(self):
        self.apply_(c.pack_web_open(1, 1, 7, 0, 0, "node7"))
        expiry = self.engine.pages[(7, 1)].expires_at_ms
        self.now += 10
        self.assertEqual(self.apply_(c.pack_web_patch(1, 1, 0, "x")).reason,
                         ApplyResult.APPLIED)
        self.assertEqual(self.engine.pages[(7, 1)].expires_at_ms, expiry)

    def test_fax_hello_capability_auto_installs_and_preserves_baseline(self):
        caps = c.CAP_TABLE | c.CAP_FAX
        result = self.apply_(c.pack_hello(7, caps, self.engine.anchor_hash, 1))
        self.assertEqual(result.reason, ApplyResult.APPLIED)
        self.assertEqual(len(self.engine.fax[7]), 600)
        self.assertEqual(bytes(self.engine.fax[7]), bytes(600))
        self.assertEqual(self.engine.peers[7].caps_mask, caps)
        custom = bytes([0xA5]) * 600
        self.engine.install_fax_baseline(7, custom)
        self.apply_(c.pack_hello(7, caps, self.engine.anchor_hash, 2))
        self.assertEqual(bytes(self.engine.fax[7]), custom)
        self.apply_(c.pack_hello(7, c.CAP_TABLE, self.engine.anchor_hash, 3))
        self.assertNotIn(7, self.engine.fax)
        self.assertEqual(self.engine.peers[7].caps_mask, c.CAP_TABLE)

    def test_keyframe_lease_renewal_preserves_fax_capability(self):
        self.apply_(c.pack_hello(7, c.CAP_FAX, self.engine.anchor_hash, 1))
        self.assertEqual(self.apply_(c.pack_keyframe(7, 340000000, -1184000000, 2)).reason,
                         ApplyResult.APPLIED)
        self.assertEqual(self.engine.peers[7].caps_mask, c.CAP_FAX)
        self.assertEqual(self.apply_(c.pack_fax_delta(0, bytes([0x80]) + bytes(9)), 7).reason,
                         ApplyResult.APPLIED)

    def test_hello_without_fax_capability_does_not_allocate_or_accept_fax(self):
        self.apply_(c.pack_hello(7, c.CAP_TABLE, self.engine.anchor_hash, 1))
        self.assertNotIn(7, self.engine.fax)
        self.engine.install_fax_baseline(7, bytes(600))
        self.assertEqual(self.apply_(c.pack_fax_delta(0, bytes(10)), 7).reason,
                         ApplyResult.DROP_PREREQ_MISMATCH)

    def test_fax_prerequisite_bounds_and_no_renewal(self):
        self.apply_(c.pack_hello(7, c.CAP_FAX, self.engine.anchor_hash, 1))
        self.assertEqual(len(self.engine.fax[7]), 600)
        expiry = self.engine.peers[7].expires_at_ms
        self.assertEqual(self.apply_(c.pack_fax_delta(60, bytes(10)), 7).reason,
                         ApplyResult.DROP_OUT_OF_BOUNDS)
        self.assertEqual(self.apply_(c.pack_fax_delta(0, bytes(10)), 7).reason,
                         ApplyResult.APPLIED)
        self.assertEqual(self.engine.peers[7].expires_at_ms, expiry)

    def test_expired_page_is_distinguished_from_ambiguous_legacy_patch(self):
        self.apply_(c.pack_web_open(1, 1, 7, 0, 0, "node7"))
        self.now += 201
        # Legacy 0x21 has zero active hosts: Gate 1 ambiguity takes precedence.
        self.assertEqual(self.apply_(c.pack_web_patch(1, 1, 0, "x")).reason,
                         ApplyResult.DROP_AMBIGUOUS_HOST)
        # Host-attributed 0x23 identifies the expired directory target.
        self.assertEqual(self.apply_(c.pack_web_patch_ex(7, 1, 1, "x")).reason,
                         ApplyResult.DROP_EXPIRED_LEASE)

    def test_web_action_sender_id_and_active_page_lease(self):
        self.assertEqual(self.apply_(c.pack_web_action(1, 1, 0)).reason,
                         ApplyResult.DROP_BAD_ID)
        self.assertEqual(self.apply_(c.pack_web_action(1, 1, 0xFFFF)).reason,
                         ApplyResult.DROP_BAD_ID)
        self.assertEqual(self.apply_(c.pack_web_action(1, 1, 7)).reason,
                         ApplyResult.DROP_PREREQ_MISMATCH)
        self.assertEqual(self.apply_(c.pack_web_patch_ex(7, 1, 1, "x")).reason,
                         ApplyResult.DROP_PREREQ_MISMATCH)
        self.apply_(c.pack_web_open(1, 1, 7, 0, 0, "node7"))
        self.assertEqual(self.apply_(c.pack_web_action(1, 1, 7)).reason,
                         ApplyResult.APPLIED)
        self.now += 201
        self.assertEqual(self.apply_(c.pack_web_action(1, 1, 7)).reason,
                         ApplyResult.DROP_EXPIRED_LEASE)

    def test_admission_vectors_execute_as_shared_contract(self):
        root = Path(__file__).resolve().parents[1]
        fixture = json.loads((root / "vectors.json").read_text())
        for vector in fixture["admission_vectors"]:
            with self.subTest(vector=vector["name"]):
                anchors = c.pack_anchor(340000000, -1184000000)
                engine = StateEngine(
                    anchors,
                    peer_lease_ms=vector.get("peer_lease_ms", 45000),
                    page_lease_ms=vector.get("page_lease_ms", 60000),
                )
                engine.register_template(1, slots={1, 2}, actions={1})
                now = vector["initial_now_ms"]
                local_hash = engine.anchor_hash

                def build(spec):
                    op = spec["op"]
                    if op == "HELLO":
                        table_hash = spec["table_hash"]
                        if table_hash == "$LOCAL_CRC32":
                            table_hash = local_hash
                        elif table_hash == "$LOCAL_CRC32_XOR_1":
                            table_hash = local_hash ^ 1
                        return c.pack_hello(spec["node_id"], 0, table_hash, 1)
                    if op == "WEB_OPEN":
                        return c.pack_web_open(spec["page_id"], spec["template_id"],
                                               spec["node_id"], 0, 0, "node")
                    if op == "WEB_PATCH":
                        return c.pack_web_patch(spec["page_id"], spec["slot_id"],
                                                spec.get("chunk_idx", 0), spec.get("value", ""))
                    if op == "WEB_PATCH_EX":
                        return c.pack_web_patch_ex(spec["node_id"], spec["page_id"],
                                                   spec["slot_id"], spec.get("value", ""))
                    if op == "WEB_ACTION":
                        return c.pack_web_action(spec["page_id"], spec["btn_id"],
                                                 spec["sender_id"])
                    if op == "TABLE_PTR":
                        return c.pack_table_ptr(spec["anchor_idx"], 0, 0, 1)
                    raise AssertionError("unknown vector operation: " + op)

                for setup in vector["setup"]:
                    result = engine.apply(build(setup), setup.get("at_ms", now),
                                          peer_id=setup.get("peer_id"))
                    self.assertEqual(result.reason, ApplyResult.APPLIED)
                now += vector.get("advance_ms", 0)
                frame = vector["frame"]
                result = engine.apply(build(frame), now, peer_id=frame.get("peer_id"))
                self.assertEqual(result.reason.value, vector["expected"])

    def test_state_digest_golden_vectors(self):
        root = Path(__file__).resolve().parents[1]
        fixture = json.loads((root / "vectors.json").read_text())
        for vector in fixture["state_digest_vectors"]:
            with self.subTest(vector=vector["name"]):
                engine = StateEngine(
                    bytes.fromhex(vector["anchors_hex"]),
                    peer_lease_ms=vector["peer_lease_ms"],
                    page_lease_ms=vector["page_lease_ms"],
                )
                for template in vector["templates"]:
                    engine.register_template(
                        template["template_id"],
                        slots=template["slots"],
                        actions=template["actions"],
                    )
                for item in vector["frames"]:
                    result = engine.apply(
                        bytes.fromhex(item["hex"]), item["at_ms"]
                    )
                    self.assertEqual(result.reason.value, item["expected"])
                self.assertEqual(engine.state_digest(), vector["expected_state"])

    def test_state_digest_is_stable_and_contains_applied_state(self):
        self.apply_(c.pack_hello(7, 0, self.engine.anchor_hash, 1))
        self.apply_(c.pack_web_open(1, 1, 7, 0, 0, "node7"))
        self.apply_(c.pack_web_patch_ex(7, 1, 2, "VENICE"))
        digest = self.engine.state_digest()
        self.assertEqual(digest["peer_table"][0]["node_id"], 7)
        self.assertEqual(digest["web_directory"][0]["slots"], {"2": "VENICE"})
        self.assertEqual(digest, self.engine.state_digest())

    def test_missing_peer_binding_is_ambiguous_but_known_expired_peer_is_expired(self):
        self.assertEqual(self.apply_(c.pack_table_ptr(0, 0, 0, 1), 7).reason,
                         ApplyResult.DROP_AMBIGUOUS_HOST)
        self.apply_(c.pack_hello(7, 0, self.engine.anchor_hash, 1))
        self.now += 101
        self.assertEqual(self.apply_(c.pack_table_ptr(0, 0, 0, 1), 7).reason,
                         ApplyResult.DROP_EXPIRED_LEASE)


if __name__ == "__main__":
    unittest.main()
