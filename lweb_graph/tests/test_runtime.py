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

    async def test_live_subscription_and_close(self):
        sid = await self.graph.open_subscription(self.event["topic"])
        await self.graph.publish(self.event)
        delivery = await self.graph.next_delivery(sid, timeout=0.2)
        self.assertEqual(delivery.phase, "LIVE")
        self.assertTrue(await self.graph.close_subscription(sid))
        self.assertEqual((await self.graph.next_delivery(sid)).phase, "CLOSED")

    async def test_rejects_expired_or_invalid_proof(self):
        expired = dict(self.event, expiresAt="2000-01-01T00:00:00Z")
        with self.assertRaises(GraphAdmissionError):
            await self.graph.publish(expired)
        invalid = dict(self.event, proof={"proofRef": "untrusted"})
        with self.assertRaises(GraphAdmissionError):
            await self.graph.publish(invalid)


if __name__ == "__main__":
    unittest.main()
