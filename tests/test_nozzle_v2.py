import unittest

from nozzle_v2 import NozzleV2


class NozzleV2Tests(unittest.TestCase):
    def test_shared_pre_auth_budget_and_identity_budgets_are_separate(self):
        nozzle = NozzleV2(shared_ingress_frames=2, shared_ingress_bytes=20,
                          identity_ingress_frames=2, identity_ingress_bytes=20)
        self.assertTrue(nozzle.admit_ingress(None, frames=1, byte_count=10, now_ms=0).allowed)
        self.assertTrue(nozzle.admit_ingress(7, frames=1, byte_count=10, now_ms=0).allowed)
        self.assertFalse(nozzle.admit_ingress(7, frames=2, byte_count=1, now_ms=1).allowed)
        self.assertTrue(nozzle.admit_ingress(8, frames=1, byte_count=10, now_ms=1).allowed)

    def test_ingress_and_egress_counters_are_independent(self):
        nozzle = NozzleV2(identity_ingress_frames=1, identity_ingress_bytes=10,
                          identity_egress_frames=1, identity_egress_bytes=10)
        self.assertTrue(nozzle.admit_ingress(7, frames=1, byte_count=10, now_ms=0).allowed)
        self.assertTrue(nozzle.admit_egress(7, frames=1, byte_count=10, now_ms=0).allowed)
        snapshot = nozzle.snapshot()["identities"]["7"]
        self.assertEqual(snapshot["ingress_frames"], 1)
        self.assertEqual(snapshot["egress_frames"], 1)

    def test_relayed_traffic_is_charged_to_original_sender(self):
        nozzle = NozzleV2(identity_ingress_frames=1, identity_ingress_bytes=10)
        decision = nozzle.admit_ingress(99, frames=1, byte_count=10,
                                        now_ms=0, relayed_from=7)
        self.assertTrue(decision.allowed)
        self.assertEqual(decision.identity, 7)
        self.assertIn("7", nozzle.snapshot()["identities"])
        self.assertNotIn("99", nozzle.snapshot()["identities"])

    def test_master_off_switch_blocks_ingress_and_egress(self):
        nozzle = NozzleV2()
        nozzle.set_enabled(False)
        self.assertEqual(nozzle.admit_ingress(None, frames=1, byte_count=13, now_ms=0).reason,
                         "NOZZLE_DISABLED")
        self.assertEqual(nozzle.admit_egress(7, frames=1, byte_count=13, now_ms=0).reason,
                         "NOZZLE_DISABLED")

    def test_window_resets_and_rejects_clock_rollback(self):
        nozzle = NozzleV2(window_ms=100, identity_ingress_frames=1)
        self.assertTrue(nozzle.admit_ingress(7, frames=1, byte_count=1, now_ms=10).allowed)
        self.assertTrue(nozzle.admit_ingress(7, frames=1, byte_count=1, now_ms=110).allowed)
        with self.assertRaises(ValueError):
            nozzle.admit_ingress(7, frames=1, byte_count=1, now_ms=100)


if __name__ == "__main__":
    unittest.main()
