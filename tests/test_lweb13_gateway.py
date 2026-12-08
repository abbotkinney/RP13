import unittest
from pathlib import Path

import rp13_codec as c
from rp13_state_engine import ApplyResult, StateEngine
from lweb13_gateway import GatewayRouter, Route, load_route_map


class GatewayRouterTests(unittest.TestCase):
    def setUp(self):
        anchors = c.pack_anchor(340000000, -1184000000)
        self.engine = StateEngine(anchors, page_lease_ms=60000)
        self.engine.register_template(0x10, slots={1, 2, 3}, actions={1})
        self.engine.apply(c.pack_web_open(2, 0x10, 7, 0, 0, "web"), 1000)
        self.route = Route(
            route_id="weather",
            host_node_id=7,
            page_id=2,
            btn_id=1,
            protocol="webhook",
            destination="https://example.invalid/callback",
            method="POST",
            event_slots={"headline": 1, "status": 2, "summary": 3},
            token_map={"Mostly sunny": "WX_SUN"},
        )
        self.router = GatewayRouter(self.engine, [self.route])

    def test_action_maps_to_external_route_after_rfc_admission(self):
        frame = c.pack_web_action(2, 1, 42, b"VENICE")
        result = self.router.handle_action(frame, 1010)
        self.assertEqual(result.outcome.reason, ApplyResult.APPLIED)
        self.assertEqual(result.invocation["sender_id"], 42)
        self.assertEqual(result.invocation["destination"], "https://example.invalid/callback")
        self.assertEqual(result.invocation["arg_bytes"], b"VENICE")
        self.assertTrue(result.invocation["correlation_id"])

    def test_same_sender_page_button_is_single_flight_without_wire_request_id(self):
        frame = c.pack_web_action(2, 1, 42)
        first = self.router.handle_action(frame, 1010)
        second = self.router.handle_action(frame, 1011)
        self.assertIsNotNone(first.invocation)
        self.assertIn("no request ID", second.error)
        self.assertTrue(self.router.complete(self.route, 42, first.invocation["correlation_id"]))
        self.assertIsNone(self.router.handle_action(frame, 1012).error)

    def test_inbound_event_maps_tokens_to_host_attributed_patch_frames(self):
        frames = self.router.event_frames("weather", {
            "headline": "VENICE",
            "status": "Mostly sunny",
            "summary": "WARM",
        })
        self.assertEqual(len(frames), 3)
        decoded = [c.decode(frame) for frame in frames]
        self.assertEqual([(x["node_id"], x["page_id"], x["slot_id"]) for x in decoded],
                         [(7, 2, 1), (7, 2, 2), (7, 2, 3)])
        self.assertEqual(decoded[1]["utf8_bytes"].split(b"\0", 1)[0], b"WX_SUN")

    def test_long_field_is_rejected_instead_of_implicitly_fragmented(self):
        with self.assertRaisesRegex(ValueError, "eight UTF-8 bytes"):
            self.router.event_frames("weather", {"headline": "This is too long"})

    def test_example_route_map_loads_as_static_routes(self):
        routes = load_route_map(Path(__file__).resolve().parents[1] / "gateway_routes.example.json")
        self.assertEqual(len(routes), 2)
        self.assertEqual(routes[0].protocol, "webhook")
        self.assertEqual((routes[0].host_node_id, routes[0].page_id, routes[0].btn_id), (7, 2, 1))

    def test_expired_or_missing_page_cannot_receive_callback(self):
        self.engine.expire(61000)
        with self.assertRaisesRegex(ValueError, "lease"):
            self.router.event_frames("weather", {"status": "OK"})


if __name__ == "__main__":
    unittest.main()
