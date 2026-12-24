import unittest

from lweb_graph.topology import LWebGraphTopologyProjection


class FakeMapRuntime:
    def snapshot(self):
        return {
            "nodes": [
                {"id": "rp13:1", "trust": "engine-admitted", "authorization": "not-authorized",
                 "last_seen_ms": 1700000000000},
                {"id": "rp13:2", "trust": "unknown", "authorization": "not-authorized"},
            ],
            "links": [
                {"id": "heard", "from": "rp13:1", "to": "rp13:2",
                 "kind": "bluebox-one-way-heard", "directed": True,
                 "transport": "lora", "metadata": {"lastHeardMs": 1700000001000}},
                {"id": "unrelated", "from": "rp13:1", "to": "rp13:2",
                 "kind": "resource-dependency", "directed": False},
                {"id": "roundtrip", "from": "rp13:2", "to": "rp13:1",
                 "kind": "sigil-physical-hyperlink", "directed": False,
                 "transport": "ble-gatt", "last_seen_ms": 1700000002000,
                 "metadata": {"negotiation": {"bidirectional": True}}},
            ],
        }


class TopologyProjectionTests(unittest.TestCase):
    def setUp(self):
        self.projection = LWebGraphTopologyProjection(FakeMapRuntime())

    def test_projects_only_known_transport_observations(self):
        result = self.projection.snapshot()
        self.assertEqual(len(result["links"]), 2)
        self.assertEqual(
            {row["direction"] for row in result["links"]},
            {"FORWARD", "BIDIRECTIONAL"},
        )
        self.assertTrue(all(row["observedAt"].endswith("Z") for row in result["links"]))

    def test_one_way_heard_remains_one_way(self):
        result = self.projection.snapshot()
        heard = next(row for row in result["links"] if row["transport"] == "lora")
        self.assertEqual(heard["fromNodeRef"], "rp13:1")
        self.assertEqual(heard["toNodeRef"], "rp13:2")
        self.assertEqual(heard["direction"], "FORWARD")

    def test_malformed_map_links_mark_projection_partial_without_crashing(self):
        class MalformedMapRuntime:
            def snapshot(self):
                return {
                    "nodes": [{"id": "rp13:1"}],
                    "links": [
                        {"from": [], "to": "rp13:1", "kind": "bluebox-one-way-heard"},
                        {"from": "rp13:1", "to": "rp13:1", "kind": "sigil-physical-hyperlink", "metadata": {"negotiation": {"bidirectional": True}}},
                    ],
                }
        result = LWebGraphTopologyProjection(MalformedMapRuntime()).snapshot()
        self.assertFalse(result["complete"])
        self.assertIn("invalid-map-link-endpoint", result["partialReasons"])
        self.assertIn("transport-link-missing-transport-or-observation-time", result["partialReasons"])

    def test_ignores_non_transport_relationships(self):
        result = self.projection.snapshot()
        self.assertNotIn("resource-dependency", [row["transport"] for row in result["links"]])


if __name__ == "__main__":
    unittest.main()
