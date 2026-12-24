import unittest

from graphql import graphql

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
