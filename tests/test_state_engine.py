import unittest

import rp13_codec as c
from rp13_state_engine import ApplyReason, StateEngine


class StateEngineAdmissionTests(unittest.TestCase):
    def setUp(self):
        self.now = 1000
        self.engine = StateEngine(c.pack_anchor(340000000, -1184000000),
                                  peer_lease_ms=45000, page_lease_ms=60000)
        self.engine.register_template(1, slots={1, 2}, actions={1})

    def apply_(self, frame, peer_id=None):
        return self.engine.apply(frame, self.now, peer_id=peer_id)

    def test_mismatched_anchor_hash_blocks_table_ptr_but_keyframe_fallback_works(self):
        self.apply_(c.pack_hello(7, 0, 0x12345678, 1))
        rejected = self.apply_(c.pack_table_ptr(0, 0, 0, 1), peer_id=7)
        self.assertEqual(rejected.reason, ApplyReason.DROP_HASH_MISMATCH)
        gps = self.apply_(c.pack_keyframe(7, 340000000, -1184000000, 2))
        self.assertEqual(gps.reason, ApplyReason.APPLIED)
        self.assertEqual(self.engine.gps[7][:2], (340000000, -1184000000))

    def test_same_page_two_hosts_exact_patch_and_legacy_quarantine(self):
        self.apply_(c.pack_web_open(1, 1, 7, 0, 0, "node7"))
        self.apply_(c.pack_web_open(1, 1, 42, 0, 0, "node42"))
        exact = self.apply_(c.pack_web_patch_ex(42, 1, 2, "VENICE"))
        self.assertEqual(exact.reason, ApplyReason.APPLIED)
        self.assertEqual(self.engine.pages[(42, 1)].slots[2], "VENICE")
        self.assertNotIn(2, self.engine.pages[(7, 1)].slots)
        legacy = self.apply_(c.pack_web_patch(1, 1, 0, "x"))
        self.assertEqual(legacy.reason, ApplyReason.DROP_AMBIGUOUS_HOST)

    def test_expiry_purges_peer_and_page_and_releases_legacy_page_ownership(self):
        self.apply_(c.pack_web_open(1, 1, 7, 0, 0, "node7"))
        self.apply_(c.pack_web_open(1, 1, 42, 0, 0, "node42"))
        self.now += 60000
        removed = self.engine.expire(self.now)
        self.assertEqual(set(removed["pages"]), {(7, 1), (42, 1)})
        self.apply_(c.pack_web_open(1, 1, 7, 0, 0, "node7"))
        accepted = self.apply_(c.pack_web_patch(1, 1, 0, "ok"))
        self.assertEqual(accepted.reason, ApplyReason.APPLIED)
        self.assertEqual(self.engine.pages[(7, 1)].slots[1], "ok")

    def test_reserved_node_ids_are_rejected(self):
        for node in (0, 0xFFFF):
            result = self.apply_(c.pack_hello(node, 0, self.engine.anchor_hash, 0)) if node == 0 else None
            if node == 0:
                self.assertEqual(result.reason, ApplyReason.DROP_BAD_ID)
        # Build the reserved ID directly because the public packer rejects it.
        frame = bytes([c.OP_HELLO]) + bytes([0xff, 0xff]) + bytes(10)
        self.assertEqual(self.apply_(frame).reason, ApplyReason.DROP_BAD_ID)

    def test_identityless_frames_need_live_peer_context(self):
        self.assertEqual(self.apply_(c.pack_table_ptr(0, 0, 0, 0), peer_id=7).reason,
                         ApplyReason.DROP_EXPIRED_LEASE)
        self.apply_(c.pack_hello(7, 0, self.engine.anchor_hash, 1))
        self.assertEqual(self.apply_(c.pack_table_ptr(0, 0, 0, 0)).reason,
                         ApplyReason.DROP_MISSING_CONTEXT)

    def test_fax_requires_peer_and_baseline(self):
        self.apply_(c.pack_hello(7, 0, self.engine.anchor_hash, 1))
        self.assertEqual(self.apply_(c.pack_fax_delta(0, bytes(10)), peer_id=7).reason,
                         ApplyReason.DROP_MISSING_PREREQUISITE)
        self.engine.install_fax_baseline(7, bytes(600))
        self.assertEqual(self.apply_(c.pack_fax_delta(60, bytes(10)), peer_id=7).reason,
                         ApplyReason.DROP_OUT_OF_BOUNDS)


if __name__ == "__main__":
    unittest.main()
