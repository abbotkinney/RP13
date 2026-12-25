import test from "node:test";
import assert from "node:assert/strict";
import {
  LWebNode,
  LWebNodeError,
} from "../dist/index.js";

const response = (body, status = 200) => new Response(JSON.stringify(body), {
  status,
  headers: { "content-type": "application/json" },
});

test("topology snapshot paginates and rejects mixed map revisions", async () => {
  const calls = [];
  const node = LWebNode.connect({
    baseUrl: "http://127.0.0.1:8099",
    fetchImpl: async (url) => {
      const parsed = new URL(url);
      calls.push(parsed.searchParams.get("offset"));
      const offset = Number(parsed.searchParams.get("offset"));
      return offset === 0
        ? response({
            schema_version: 1, revision: 8, nodes: [{ id: "a" }],
            links: [], observations: [], mnp: {}, nodes_total: 2,
            links_total: 0, observations_total: 0, offset: 0, limit: 1, next_offset: 1,
          })
        : response({
            schema_version: 1, revision: 8, nodes: [{ id: "b" }],
            links: [], observations: [], mnp: {}, nodes_total: 2,
            links_total: 0, observations_total: 0, offset: 1, limit: 1, next_offset: null,
          });
    },
  });
  const snapshot = await node.topology.snapshot({ pageSize: 1 });
  assert.deepEqual(calls, ["0", "1"]);
  assert.equal(snapshot.revision, 8);
  assert.deepEqual(snapshot.nodes.map((item) => item.id), ["a", "b"]);
  assert.equal(snapshot.pagesRead, 2);
});

test("topology snapshot refuses a changing revision", async () => {
  let call = 0;
  const node = LWebNode.connect({
    baseUrl: "http://127.0.0.1:8099",
    fetchImpl: async () => {
      call += 1;
      return response({
        schema_version: 1, revision: call, nodes: [], links: [], observations: [],
        mnp: {}, nodes_total: 0, links_total: 0, observations_total: 0,
        offset: call === 1 ? 0 : 1, limit: 1, next_offset: call === 1 ? 1 : null,
      });
    },
  });
  await assert.rejects(
    () => node.topology.snapshot({ pageSize: 1 }),
    (error) => error instanceof LWebNodeError && error.code === "CONFLICT",
  );
});

test("resource lookup returns manifest metadata and never fabricates content", async () => {
  const manifest = {
    canonical_name: "lweb://site/sensor",
    rid: "rid-1",
    cid: "cid-1",
    revision: 2,
    size: 12,
    media_type: "application/json",
    issued_at: 100,
    expires_at: null,
    expired: false,
    publisher: "node-a",
    dependencies: [],
    signature_present: true,
  };
  const node = LWebNode.connect({
    baseUrl: "http://127.0.0.1:8099",
    fetchImpl: async () => response({
      resources: [manifest], total: 1, offset: 0, limit: 500, next_offset: null,
    }),
  });
  assert.deepEqual(await node.resources.resolve("lweb://site/sensor"), manifest);
  await assert.rejects(
    () => node.resources.fetchContent("lweb://site/sensor"),
    (error) => error instanceof LWebNodeError && error.code === "API_NOT_AVAILABLE",
  );
});

test("unimplemented Connectivity and Assistance operations fail explicitly", async () => {
  const node = LWebNode.connect({ baseUrl: "http://127.0.0.1:8099" });
  await assert.rejects(
    () => node.connectivity.status(),
    (error) => error instanceof LWebNodeError && error.code === "API_NOT_AVAILABLE",
  );
  await assert.rejects(
    () => node.assistance.request({ capability: "compute" }),
    (error) => error instanceof LWebNodeError && error.code === "API_NOT_AVAILABLE",
  );
  await assert.rejects(
    () => node.assistance.subscribe("request-ref", () => undefined),
    (error) => error instanceof LWebNodeError && error.code === "API_NOT_AVAILABLE",
  );
});

test("capabilities distinguish configured Graph client from host readiness", () => {
  const node = LWebNode.connect({
    baseUrl: "http://127.0.0.1:8099",
    graph: { httpUrl: "http://127.0.0.1:4000/graphql" },
  });
  const capabilities = node.capabilities();
  assert.equal(capabilities.apis.graph.client, "implemented");
  assert.equal(capabilities.apis.graph.host, "not-probed");
  assert.deepEqual(capabilities.apis.graph.operations, ["publish", "query", "discover"]);
  assert.equal(capabilities.apis.assistance.host, "not-exposed");
});

test("topology rejects non-advancing pagination metadata", async () => {
  const node = LWebNode.connect({
    baseUrl: "http://127.0.0.1:8099",
    fetchImpl: async () => response({
      schema_version: 1, revision: 1, nodes: [], links: [], observations: [],
      mnp: {}, nodes_total: 0, links_total: 0, observations_total: 0,
      offset: 0, limit: 10, next_offset: 0,
    }),
  });
  await assert.rejects(
    () => node.topology.page({ limit: 10 }),
    (error) => error instanceof LWebNodeError && error.code === "INVALID_RESPONSE",
  );
});

test("resource endpoint rejects pagination metadata for a different request", async () => {
  const node = LWebNode.connect({
    baseUrl: "http://127.0.0.1:8099",
    fetchImpl: async () => response({
      resources: [], total: 0, offset: 5, limit: 10, next_offset: null,
    }),
  });
  await assert.rejects(
    () => node.resources.page({ offset: 0, limit: 10 }),
    (error) => error instanceof LWebNodeError && error.code === "INVALID_RESPONSE",
  );
});

test("invalid pagination inputs are rejected before network access", async () => {
  const node = LWebNode.connect({
    baseUrl: "http://127.0.0.1:8099",
    fetchImpl: async () => { throw new Error("network should not be called"); },
  });
  await assert.rejects(
    () => node.topology.page({ limit: 501 }),
    (error) => error instanceof LWebNodeError && error.code === "INVALID_ARGUMENT",
  );
});

test("Graph namespace delegates to the preserved @lweb/graph client", async () => {
  let operation = "";
  const node = LWebNode.connect({
    baseUrl: "http://127.0.0.1:8099",
    graph: { httpUrl: "http://127.0.0.1:4000/graphql" },
    fetchImpl: async (_url, init) => {
      operation = JSON.parse(init.body).query;
      return response({
        data: { graphQuery: { events: [], historyComplete: true, partialReasons: [] } },
      });
    },
  });
  const result = await node.graph.query({
    topic: { namespace: "site", name: "sensors" },
    limit: 10,
  });
  assert.deepEqual(result.events, []);
  assert.match(operation, /query LWebGraphQuery/);
});

test("Graph methods fail closed when no Graph endpoint is configured", async () => {
  const node = LWebNode.connect({ baseUrl: "http://127.0.0.1:8099" });
  assert.equal(node.capabilities().apis.graph.host, "not-configured");
  await assert.rejects(
    () => node.graph.discover(),
    (error) => error instanceof LWebNodeError && error.code === "API_NOT_AVAILABLE",
  );
});
