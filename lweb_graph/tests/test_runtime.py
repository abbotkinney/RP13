import unittest
from lweb_graph.runtime import GraphAdmissionError, LWebGraphRuntime


class MapRuntime:
    def snapshot(self):
        return {"nodes": [], "links": []}


class GraphRuntimeTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.graph = LWebGraphRuntime(
            MapRuntime(), validate_event=lambda event, payload, peer: event["proof"].get("proofRef") == "verified"
        )
        self.event = {
            "topic": {"namespace": "demo", "name": "updates"},
            "kind": "update", "payload": b"event bytes",
            "contentType": "application/octet-stream",
            "createdAt": "2026-12-24T00:00:00Z",
            "publisherPid": "participant:1",
            "proof": {"participantPid": "participant:1", "credentialRef": "cred:1",
                      "proofRef": "verified", "proofProfile": "approved-profile"},
        }

    async def test_discovery_does_not_treat_topology_refs_as_peer_ids(self):
        class TopologyMapRuntime:
            def snapshot(self):
                return {
                    "nodes": [
                        {"id": "map-node:a", "trust": "unknown", "authorization": "not-authorized"}
                    ],
                    "links": [
                        {"id": "heard", "from": "map-node:a", "to": "map-node:b",
                         "kind": "bluebox-one-way-heard", "directed": True,
                         "transport": "lora", "metadata": {"lastHeardMs": 1700000000000}}
                    ],
                }
        graph = LWebGraphRuntime(
            TopologyMapRuntime(),
            validate_event=lambda event, payload, peer: True,
        )
        result = graph.discover()
        self.assertEqual(result["peers"][0]["nodeRef"], "map-node:a")
        self.assertIsNone(result["peers"][0]["peerId"])
        self.assertEqual(result["peers"][0]["reachability"][0]["targetNodeRef"], "map-node:b")
        self.assertIsNone(result["peers"][0]["reachability"][0]["targetPeerId"])

    async def test_fails_closed_without_verifier(self):
        graph = LWebGraphRuntime(MapRuntime())
        with self.assertRaises(GraphAdmissionError):
            await graph.publish(self.event)

    async def test_publish_query_and_duplicate_suppression(self):
        receipt = await self.graph.publish(self.event)
        self.assertEqual(receipt["status"], "ACCEPTED_LOCAL")
        duplicate = await self.graph.publish(self.event)
        self.assertTrue(duplicate["duplicate"])
        result = await self.graph.query(self.event["topic"])
        self.assertEqual(len(result["events"]), 1)
        self.assertEqual(result["events"][0].payload, b"event bytes")

    async def test_deduplication_uses_the_complete_event_not_payload_alone(self):
        first = await self.graph.publish(self.event)
        self.assertFalse(first["duplicate"])
        distinct = dict(self.event, kind="different-kind")
        second = await self.graph.publish(distinct)
        self.assertFalse(second["duplicate"])
        repeated = await self.graph.publish(self.event)
        self.assertTrue(repeated["duplicate"])
        result = await self.graph.query(self.event["topic"])
        self.assertEqual([item.kind for item in result["events"]],
                         ["update", "different-kind"])

    async def test_live_subscription_and_close(self):
        sid = await self.graph.open_subscription(self.event["topic"])
        await self.graph.publish(self.event)
        delivery = await self.graph.next_delivery(sid, timeout=0.2)
        self.assertEqual(delivery.phase, "LIVE")
        self.assertTrue(await self.graph.close_subscription(sid))
        self.assertEqual((await self.graph.next_delivery(sid)).phase, "CLOSED")


    async def test_subscription_replays_history_then_transitions_to_live_without_gap(self):
        await self.graph.publish(dict(self.event, payload=b"before-1"))
        await self.graph.publish(dict(self.event, payload=b"before-2"))
        sid = await self.graph.open_subscription(self.event["topic"], history=True)
        await self.graph.publish(dict(self.event, payload=b"after-open"))
        first = await self.graph.next_delivery(sid)
        second = await self.graph.next_delivery(sid)
        boundary = await self.graph.next_delivery(sid)
        live = await self.graph.next_delivery(sid, timeout=0.2)
        self.assertEqual([first.phase, second.phase, boundary.phase, live.phase],
                         ["HISTORY", "HISTORY", "HISTORY_COMPLETE", "LIVE"])
        self.assertEqual([first.event.payload, second.event.payload],
                         [b"before-1", b"before-2"])
        self.assertEqual(live.event.payload, b"after-open")
        self.assertEqual(boundary.cursor, await self.graph.subscription_initial_cursor(sid))


    async def test_graph_events_cursor_replay_replaces_queued_live_snapshot(self):
        first_receipt = await self.graph.publish(dict(self.event, payload=b"first"))
        sid = await self.graph.open_subscription(self.event["topic"])
        await self.graph.publish(dict(self.event, payload=b"second"))
        await self.graph.replay_subscription(sid, after=first_receipt["cursor"])
        replay = await self.graph.next_delivery(sid)
        boundary = await self.graph.next_delivery(sid)
        self.assertEqual(replay.phase, "HISTORY")
        self.assertEqual(replay.event.payload, b"second")
        self.assertEqual(boundary.phase, "HISTORY_COMPLETE")
        await self.graph.publish(dict(self.event, payload=b"third"))
        live = await self.graph.next_delivery(sid, timeout=0.2)
        self.assertEqual(live.phase, "LIVE")
        self.assertEqual(live.event.payload, b"third")

    async def test_subscription_history_cursor_resumes_and_reports_eviction_gap(self):
        graph = LWebGraphRuntime(MapRuntime(), validate_event=lambda event, payload, peer: True,
                                 history_limit=2)
        for payload in (b"one", b"two", b"three"):
            await graph.publish(dict(self.event, payload=payload))
        sid = await graph.open_subscription(self.event["topic"], history=True)
        one = await graph.next_delivery(sid)
        two = await graph.next_delivery(sid)
        boundary = await graph.next_delivery(sid)
        self.assertEqual([one.event.payload, two.event.payload], [b"two", b"three"])
        self.assertEqual(boundary.phase, "HISTORY_COMPLETE")
        self.assertEqual(boundary.detail, "partial:cursor-precedes-retained-history")

    async def test_subscription_history_filters_kinds_and_live_events(self):
        await self.graph.publish(dict(self.event, kind="skip", payload=b"a"))
        await self.graph.publish(dict(self.event, kind="keep", payload=b"b"))
        sid = await self.graph.open_subscription(self.event["topic"], history=True,
                                                 kinds=["keep"])
        history = await self.graph.next_delivery(sid)
        boundary = await self.graph.next_delivery(sid)
        self.assertEqual(history.event.payload, b"b")
        self.assertEqual(boundary.phase, "HISTORY_COMPLETE")
        await self.graph.publish(dict(self.event, kind="skip", payload=b"c"))
        await self.graph.publish(dict(self.event, kind="keep", payload=b"d"))
        live = await self.graph.next_delivery(sid, timeout=0.2)
        self.assertEqual(live.phase, "LIVE")
        self.assertEqual(live.event.payload, b"d")

    async def test_subscription_rejects_future_or_unscoped_history_cursor(self):
        with self.assertRaises(GraphAdmissionError):
            await self.graph.open_subscription(self.event["topic"], after="bad")
        future = self.graph._cursor(1, ("demo", "updates"))
        with self.assertRaises(GraphAdmissionError):
            await self.graph.open_subscription(self.event["topic"], history=True, after=future)

    async def test_live_queue_overflow_closes_instead_of_silently_dropping(self):
        sid = await self.graph.open_subscription(self.event["topic"], queue_size=1)
        await self.graph.publish(dict(self.event, payload=b"one"))
        await self.graph.publish(dict(self.event, payload=b"two"))
        delivery = await self.graph.next_delivery(sid)
        self.assertEqual(delivery.phase, "CLOSED")
        self.assertIn("overflow", delivery.detail)

    async def test_rejects_expired_or_invalid_proof(self):
        expired = dict(self.event, expiresAt="2000-01-01T00:00:00Z")
        with self.assertRaises(GraphAdmissionError):
            await self.graph.publish(expired)
        invalid = dict(self.event, proof={"proofRef": "untrusted"})
        with self.assertRaises(GraphAdmissionError):
            await self.graph.publish(invalid)

    async def test_cursor_survives_history_eviction_and_reports_gap(self):
        graph = LWebGraphRuntime(
            MapRuntime(),
            validate_event=lambda event, payload, peer: True,
            history_limit=2,
        )
        for payload in (b"one", b"two", b"three"):
            event = dict(self.event, payload=payload)
            await graph.publish(event)
        stale = await graph.query(self.event["topic"], after=None, limit=10)
        self.assertEqual([item.payload for item in stale["events"]], [b"two", b"three"])
        self.assertFalse(stale["historyComplete"])
        self.assertEqual(stale["partialReasons"], ["cursor-precedes-retained-history"])
        cursor = stale["events"][0].sequence
        resumed = await graph.query(self.event["topic"], after=graph._cursor(cursor, ("demo", "updates")))
        self.assertEqual([item.payload for item in resumed["events"]], [b"three"])
        self.assertTrue(resumed["historyComplete"])

    async def test_cursor_is_scoped_to_its_topic(self):
        receipt = await self.graph.publish(self.event)
        other_topic = {"namespace": "demo", "name": "other"}
        with self.assertRaises(GraphAdmissionError):
            await self.graph.query(other_topic, after=receipt["cursor"])

    async def test_kind_filter_cursor_uses_event_sequence(self):
        graph = LWebGraphRuntime(MapRuntime(), validate_event=lambda event, payload, peer: True)
        await graph.publish(dict(self.event, kind="ignored", payload=b"a"))
        await graph.publish(dict(self.event, kind="wanted", payload=b"b"))
        result = await graph.query(self.event["topic"], kinds=["wanted"])
        self.assertEqual([item.payload for item in result["events"]], [b"b"])
        self.assertEqual(result["events"][0].sequence, 2)

    async def test_subscription_lease_expires_and_releases_state(self):
        graph = LWebGraphRuntime(MapRuntime(), validate_event=lambda event, payload, peer: True, subscription_ttl_seconds=1)
        sid = await graph.open_subscription(self.event["topic"])
        graph._subscriptions[sid].deadline = __import__("time").monotonic() - 1
        delivery = await graph.next_delivery(sid)
        self.assertEqual(delivery.phase, "CLOSED")
        self.assertNotIn(sid, graph._subscriptions)

    async def test_close_subscription_is_idempotent(self):
        sid = await self.graph.open_subscription(self.event["topic"])
        self.assertTrue(await self.graph.close_subscription(sid))
        self.assertTrue(await self.graph.close_subscription(sid))

    async def test_publish_rejects_non_object_event(self):
        with self.assertRaises(GraphAdmissionError):
            await self.graph.publish(None)

    async def test_close_wakes_waiting_subscriber(self):
        sid = await self.graph.open_subscription(self.event["topic"])
        waiting = __import__("asyncio").create_task(self.graph.next_delivery(sid))
        await __import__("asyncio").sleep(0)
        self.assertTrue(await self.graph.close_subscription(sid))
        delivery = await __import__("asyncio").wait_for(waiting, timeout=0.2)
        self.assertEqual(delivery.phase, "CLOSED")


if __name__ == "__main__":
    unittest.main()
