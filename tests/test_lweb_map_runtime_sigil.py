import unittest
from types import SimpleNamespace

from lweb_map_runtime import LWebMapRuntime


class FakeRp13Engine:
    anchor_hash = 0xED5DE7E1
    state = SimpleNamespace(peers={})

    def process_frame(self, *args, **kwargs):
        raise AssertionError("not used")

    def snapshot(self):
        return {"gps": [], "peer_table": [], "framebuffer": []}


class SigilMapRuntimeTests(unittest.TestCase):
    def setUp(self):
        self.runtime = LWebMapRuntime(FakeRp13Engine())
        self.runtime.nodes["local:100"] = {"id": "local:100", "source": "local-host"}
        self.runtime.nodes["rp13:101"] = {"id": "rp13:101", "source": "test"}

    def test_records_round_trip_link_in_authoritative_topology(self):
        parent = (100 ^ (100 >> 5) ^ (100 >> 10)) & 31
        child = (101 ^ (101 >> 5) ^ (101 >> 10)) & 31
        snapshot = self.runtime.record_sigil_hyperlink(
            local_node_id=100, peer_node_id=101,
            parent_sigil=parent, child_sigil=child,
            edge_token=parent ^ child, table_hash="ed5de7e1",
            session_id="0123456789abcdef", role="parent",
            round_trip_ms=18, observed_at_ms=123456789,
        )
        link = next(x for x in snapshot["links"] if x["id"].startswith("sigil-phy:"))
        self.assertEqual(link["from"], "local:100")
        self.assertEqual(link["to"], "rp13:101")
        self.assertEqual(link["kind"], "sigil-physical-hyperlink")
        self.assertEqual(link["transport"], "ble-gatt")
        self.assertEqual(link["state"], "verified")
        self.assertEqual(link["authorization"], "not-authorized")
        self.assertFalse(link["metadata"]["negotiation"]["authenticated"])
        self.assertEqual(link["metadata"]["sigil"]["bits"], 5)
        updated = self.runtime.record_sigil_hyperlink(
            local_node_id=100, peer_node_id=101,
            parent_sigil=parent, child_sigil=child,
            edge_token=parent ^ child, table_hash="ed5de7e1",
            session_id="fedcba9876543210", role="parent",
            round_trip_ms=22, observed_at_ms=123456999,
        )
        current_links = [x for x in updated["links"] if x["id"] == "sigil-phy:100:101"]
        self.assertEqual(len(current_links), 1)
        self.assertEqual(current_links[0]["metadata"]["negotiation"]["sessionId"], "fedcba9876543210")

    def test_rejects_wrong_pointer_role_and_table(self):
        parent = (100 ^ (100 >> 5) ^ (100 >> 10)) & 31
        child = (101 ^ (101 >> 5) ^ (101 >> 10)) & 31
        base = dict(local_node_id=100, peer_node_id=101, parent_sigil=parent,
                    child_sigil=child, edge_token=parent ^ child,
                    table_hash="ed5de7e1", session_id="0123456789abcdef",
                    role="parent", round_trip_ms=1, observed_at_ms=10)
        with self.assertRaisesRegex(ValueError, "reverse pointer"):
            self.runtime.record_sigil_hyperlink(**{**base, "edge_token": 0})
        with self.assertRaisesRegex(ValueError, "role"):
            self.runtime.record_sigil_hyperlink(**{**base, "role": "child"})
        with self.assertRaisesRegex(ValueError, "table"):
            self.runtime.record_sigil_hyperlink(**{**base, "table_hash": "00000000"})

    def test_requires_both_nodes_in_shared_topology(self):
        parent = (100 ^ (100 >> 5) ^ (100 >> 10)) & 31
        child = (102 ^ (102 >> 5) ^ (102 >> 10)) & 31
        with self.assertRaisesRegex(ValueError, "both local and peer"):
            self.runtime.record_sigil_hyperlink(
                local_node_id=100, peer_node_id=102, parent_sigil=parent,
                child_sigil=child, edge_token=parent ^ child,
                table_hash="ed5de7e1", session_id="0123456789abcdef",
                role="parent", round_trip_ms=1, observed_at_ms=10,
            )


if __name__ == "__main__":
    unittest.main()
