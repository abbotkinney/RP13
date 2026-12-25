import unittest

from graphql import graphql, parse, subscribe

from lweb_graph.graphql import build_graphql_schema
from lweb_graph.runtime import LWebGraphRuntime


class MapRuntime:
    def snapshot(self):
        return {"nodes": [], "links": []}


class GraphQLBindingTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.runtime = LWebGraphRuntime(
            MapRuntime(),
            validate_event=lambda event, payload, peer: event["proof"]["proofRef"] == "proof:ok",
        )
        self.schema = build_graphql_schema(self.runtime)

    async def test_discovery_keeps_topology_refs_separate_from_peer_ids(self):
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
        runtime = LWebGraphRuntime(
            TopologyMapRuntime(),
            validate_event=lambda event, payload, peer: True,
        )
        schema = build_graphql_schema(runtime)
        result = await graphql(schema, """
          query {
            discover(input: {limit: 10}) {
              peers {
                nodeRef
                peerId
                reachability { targetNodeRef targetPeerId }
              }
            }
          }
        """)
        self.assertIsNone(result.errors)
        node = result.data["discover"]["peers"][0]
        self.assertEqual(node["nodeRef"], "map-node:a")
        self.assertIsNone(node["peerId"])
        self.assertEqual(node["reachability"][0]["targetNodeRef"], "map-node:b")
        self.assertIsNone(node["reachability"][0]["targetPeerId"])

    async def test_graphql_publish_is_disabled_without_mtls_session(self):
        mutation = """
        mutation {
          publish(input: {
            topic: {namespace: "demo", name: "events"}
            kind: "note"
            payload: "aGk"
            contentType: "text/plain"
            createdAt: "2026-12-24T00:00:00Z"
            publisherPid: "pid:1"
            proof: {
              participantPid: "pid:1"
              credentialRef: "cred:1"
              proofRef: "proof:ok"
              proofProfile: "profile:v1"
            }
          }) { status }
        }
        """
        result = await graphql(self.schema, mutation)
        self.assertIsNotNone(result.errors)
        self.assertIn("authenticated mTLS identity ingress", str(result.errors[0]))


    async def test_subscription_replays_history_then_streams_live_events(self):
        await self.runtime.publish({
            "topic": {"namespace": "demo", "name": "events"},
            "kind": "note", "payload": b"before",
            "contentType": "text/plain", "createdAt": "2026-12-24T00:00:00Z",
            "publisherPid": "pid:1",
            "proof": {"participantPid": "pid:1", "credentialRef": "cred:1",
                      "proofRef": "proof:ok", "proofProfile": "profile:v1"},
        })
        opened = await graphql(self.schema, """
          mutation {
            openSubscription(input: {
              topic: {namespace: "demo", name: "events"}
              history: AVAILABLE
            }) { subscriptionId historyRequested initialCursor }
          }
        """)
        self.assertIsNone(opened.errors)
        sid = opened.data["openSubscription"]["subscriptionId"]
        stream = await subscribe(self.schema, parse(
            'subscription { graphEvents(subscriptionId: "' + sid + '") { phase event { kind payload } cursor detail } }'
        ))
        self.assertFalse(hasattr(stream, "errors"))
        first = await anext(stream)
        boundary = await anext(stream)
        self.assertEqual(first.data["graphEvents"]["phase"], "HISTORY")
        self.assertEqual(first.data["graphEvents"]["event"]["payload"], "YmVmb3Jl")
        self.assertEqual(boundary.data["graphEvents"]["phase"], "HISTORY_COMPLETE")
        await self.runtime.publish({
            "topic": {"namespace": "demo", "name": "events"},
            "kind": "note", "payload": b"after",
            "contentType": "text/plain", "createdAt": "2026-12-24T00:00:01Z",
            "publisherPid": "pid:1",
            "proof": {"participantPid": "pid:1", "credentialRef": "cred:1",
                      "proofRef": "proof:ok", "proofProfile": "profile:v1"},
        })
        live = await anext(stream)
        self.assertEqual(live.data["graphEvents"]["phase"], "LIVE")
        self.assertEqual(live.data["graphEvents"]["event"]["payload"], "YWZ0ZXI")
        await stream.aclose()

    async def test_graphql_publish_fails_closed_without_approved_proof(self):
        mutation = """
        mutation {
          publish(input: {
            topic: {namespace: "demo", name: "events"}
            kind: "note"
            payload: "aGk"
            contentType: "text/plain"
            createdAt: "2026-12-24T00:00:00Z"
            publisherPid: "pid:1"
            proof: {
              participantPid: "pid:1"
              credentialRef: "cred:1"
              proofRef: "untrusted"
              proofProfile: "profile:v1"
            }
          }) { status }
        }
        """
        result = await graphql(self.schema, mutation)
        self.assertIsNotNone(result.errors)


if __name__ == "__main__":
    unittest.main()
