import unittest
import rp13_codec as codec
from rp13_engine import UnifiedRP13Engine
from lweb_map_runtime import LWebMapRuntime

class MNPMapRuntimeTests(unittest.TestCase):
    def setUp(self):
        self.engine = UnifiedRP13Engine(codec.pack_anchor(339872400, -1184491600))
        self.runtime = LWebMapRuntime(self.engine)
        self.bundle = {
            "schema": "lweb.mnp/1", "version": 1,
            "nodes": [
                {"id": "phone-1", "membership": "member", "delivery_mode": "store-forward",
                 "transports": ["rf", "wifi"], "last_round_trip_ms": 9000,
                 "round_trip_ms": 120, "evidence": "observed"},
                {"id": "radio-2", "lat": 34.05, "lon": -118.25},
            ],
            "links": [{"id": "p-r", "from": "phone-1", "to": "radio-2",
                       "transport": "rf", "observed_at_ms": 9000, "evidence": "observed"}],
            "observations": [{"id": "heard-1", "subject": "radio-2",
                              "kind": "heard-peer", "observed_at_ms": 9000}],
        }

    def test_mnp_hydrates_shared_runtime_semantic_state(self):
        snap = self.runtime.import_mnp(self.bundle, now_ms=10000)
        phone = next(n for n in snap["nodes"] if n["id"] == "mnp:phone-1")
        link = next(l for l in snap["links"] if l["id"] == "mnp-link:p-r")
        self.assertEqual(phone["membership"], "candidate")
        self.assertEqual(phone["authorization"], "not-authorized")
        self.assertEqual(phone["trust"], "mnp-reported")
        self.assertEqual(link["directed"], True)
        self.assertEqual(link["state"], "discovered")
        self.assertEqual(snap["mnp"]["counts"]["nodes"], 2)
        self.assertEqual(len(snap["observations"]), 1)

    def test_bad_records_are_skipped_without_stopping_good_records(self):
        bundle = dict(self.bundle)
        bundle["nodes"] = self.bundle["nodes"] + [{"id": "bad", "lat": 91, "lon": 0}, {"label": "missing"}]
        bundle["links"] = self.bundle["links"] + [{"from": "phone-1", "to": "unknown"}]
        snap = self.runtime.import_mnp(bundle, now_ms=10000)
        self.assertTrue(any(n["id"] == "mnp:phone-1" for n in snap["nodes"]))
        self.assertIsNone(next(n for n in snap["nodes"] if n["id"] == "mnp:bad")["lat"])
        self.assertGreaterEqual(snap["mnp"]["counts"]["rejected"], 3)

    def test_unsupported_version_is_soft_rejection_and_preserves_existing_state(self):
        before = self.runtime.snapshot()
        result = self.runtime.import_mnp({"schema": "unknown", "version": 9, "nodes": [{"id": "x"}]})
        self.assertEqual(result["mnp"]["accepted"], False)
        self.assertEqual(result["nodes"], before["nodes"])

    def test_mnp_records_never_authorize_a_node(self):
        snap = self.runtime.import_mnp(self.bundle, now_ms=10000)
        self.assertTrue(all(n["authorization"] == "not-authorized" for n in snap["nodes"] if n["source"] == "mnp"))

if __name__ == "__main__":
    unittest.main()
