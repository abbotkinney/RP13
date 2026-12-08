import unittest

import rp13_codec as c
from rp13_receiver import ReceiverState


class ReceiverStateTests(unittest.TestCase):
    def setUp(self):
        self.now = 100.0
        self.state = ReceiverState(c.pack_anchor(340000000, -1184000000),
                                   lease_seconds=30,
                                   clock=lambda: self.now)
        self.state.register_template(1, slots={1, 2}, actions={1, 2})

    def test_web_directory_is_compound_key_and_patch_is_host_attributed(self):
        self.state.process(c.pack_web_open(1, 1, 7, 0, 0, "home"))
        self.state.process(c.pack_web_open(1, 1, 8, 0, 0, "home"))
        patch = c.pack_web_patch_ex(8, 1, 2, "VENICE")
        result = self.state.process(patch)
        self.assertEqual(result["status"], "accepted")
        self.assertEqual(self.state.directory[(8, 1)].slots[2], "VENICE")
        self.assertNotIn(2, self.state.directory[(7, 1)].slots)

    def test_legacy_patch_drops_when_page_id_is_ambiguous(self):
        self.state.process(c.pack_web_open(1, 1, 7, 0, 0, "home"))
        self.state.process(c.pack_web_open(1, 1, 8, 0, 0, "home"))
        result = self.state.process(c.pack_web_patch(1, 1, 0, "x"))
        self.assertEqual(result["reason"], "legacy_patch_unassociated_or_ambiguous")

    def test_directory_lease_expiry(self):
        self.state.process(c.pack_web_open(1, 1, 7, 0, 0, "home"))
        self.now += 31
        self.assertEqual(self.state.expire(), [(7, 1)])

    def test_table_pointer_requires_matching_peer_table_hash(self):
        self.state.process(c.pack_hello(7, 0, self.state.anchor_hash, 1))
        result = self.state.process(c.pack_table_ptr(0, 5, -4, 9), peer_id=7)
        self.assertEqual(result["status"], "accepted")
        self.assertEqual((result["lat_e7"], result["lon_e7"]),
                         (339999996, -1183999995))

    def test_table_pointer_rejects_hash_mismatch_and_unknown_anchor(self):
        self.state.process(c.pack_hello(7, 0, 123, 1))
        self.assertEqual(self.state.process(c.pack_table_ptr(0, 0, 0, 0),
                                            peer_id=7)["reason"],
                         "anchor_table_hash_mismatch")
        self.state.peers[7].table_hash = self.state.anchor_hash
        self.assertEqual(self.state.process(c.pack_table_ptr(1, 0, 0, 0),
                                            peer_id=7)["reason"],
                         "anchor_index_out_of_range")

    def test_fax_delta_requires_explicit_baseline_and_xors_one_row(self):
        delta = c.pack_fax_delta(3, bytes([0xFF] * 10))
        self.assertEqual(self.state.process(delta, peer_id=7)["reason"],
                         "missing_fax_baseline")
        self.state.install_fax_baseline(7, bytes(600))
        result = self.state.process(delta, peer_id=7)
        self.assertEqual(result["status"], "accepted")
        self.assertEqual(result["framebuffer"][30:40], bytes([0xFF] * 10))
        self.assertEqual(result["framebuffer"][:30], bytes(30))

    def test_fax_delta_rejects_rows_outside_80_by_60(self):
        self.state.install_fax_baseline(7, bytes(600))
        self.assertEqual(self.state.process(c.pack_fax_delta(60, bytes(10)),
                                            peer_id=7)["reason"],
                         "fax_row_out_of_range")

    def test_template_and_slot_must_be_installed_locally(self):
        self.assertEqual(self.state.process(c.pack_web_open(1, 99, 7, 0, 0, "x"))["reason"],
                         "template_not_installed")
        self.state.process(c.pack_web_open(1, 1, 7, 0, 0, "x"))
        self.assertEqual(self.state.process(c.pack_web_patch_ex(7, 1, 9, "x"))["reason"],
                         "slot_not_in_cached_template")

    def test_action_ids_are_resolved_locally(self):
        self.state.process(c.pack_web_open(1, 1, 7, 0, 0, "home"))
        self.assertEqual(self.state.process(c.pack_web_action(1, 1, 9))["status"],
                         "accepted")
        self.assertEqual(self.state.process(c.pack_web_action(1, 99, 9))["reason"],
                         "action_not_in_cached_template")


if __name__ == "__main__":
    unittest.main()
