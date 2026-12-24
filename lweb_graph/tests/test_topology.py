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

    def test_does_not_turn_one_way_heard_into_reverse_reachability(self):
        result = self.projection.discover()
        peer_one = next(row for row in result["peers"] if row["peerId"] == "rp13:1")
        peer_two = next(row for row in result["peers"] if row["peerId"] == "rp13:2")
        self.assertIn("rp13:2", [row["targetPeerId"] for row in peer_one["reachability"]])
        heard_reverse = [
            row for row in peer_two["reachability"]
            if row["targetPeerId"] == "rp13:1" and row["transport"] == "lora"
        ]
        self.assertEqual(heard_reverse, [])

    def test_ignores_non_transport_relationships(self):
        result = self.projection.snapshot()
        self.assertNotIn("resource-dependency", [row["transport"] for row in result["links"]])


if __name__ == "__main__":
    unittest.main()
