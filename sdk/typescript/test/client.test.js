import test from "node:test";
import assert from "node:assert/strict";
import { LWebGraph, LWebGraphError } from "../dist/index.js";

test("publish sends the GraphQL operation and returns the receipt", async () => {
  let sent;
  const receipt = {
    status: "ACCEPTED_LOCAL",
    evaluatedAt: "2026-12-24T20:00:00Z",
    peerReceiptCount: 0,
    rejectionCode: null,
    detail: null,
  };
  const graph = new LWebGraph({
    httpUrl: "https://example.invalid/graphql",
    headers: { authorization: "Bearer test-token" },
    fetchImpl: async (_url, init) => {
      sent = { headers: init.headers, body: JSON.parse(init.body) };
      return new Response(JSON.stringify({ data: { publish: receipt } }), {
        status: 200,
        headers: { "content-type": "application/json" },
      });
    },
  });

  const input = {
    topic: { namespace: "home", name: "sensors" },
    kind: "temperature",
    payload: "AQID",
    contentType: "application/octet-stream",
    createdAt: "2026-12-24T20:00:00Z",
    publisherPid: "device-7",
    proof: {
      participantPid: "device-7",
      credentialRef: "keys/device-7",
      proofRef: "proofs/device-7/1",
      proofProfile: "negotiated-integrity-profile",
    },
  };

  assert.deepEqual(await graph.publish(input), receipt);
  assert.equal(sent.headers.authorization, "Bearer test-token");
  assert.match(sent.body.query, /mutation LWebGraphPublish/);
  assert.deepEqual(sent.body.variables.input, input);
});

test("GraphQL errors become LWebGraphError", async () => {
  const graph = new LWebGraph({
    httpUrl: "https://example.invalid/graphql",
    fetchImpl: async () => new Response(JSON.stringify({
      errors: [{ message: "publisher not authorized", extensions: { code: "UNAUTHORIZED" } }],
    }), {
      status: 200,
      headers: { "content-type": "application/json" },
    }),
  });

  await assert.rejects(
    () => graph.discover(),
    (error) => error instanceof LWebGraphError &&
      error.message === "publisher not authorized" &&
      error.code === "UNAUTHORIZED",
  );
});

test("HTTP failures are surfaced with a stable error code", async () => {
  const graph = new LWebGraph({
    httpUrl: "https://example.invalid/graphql",
    fetchImpl: async () => new Response("unavailable", { status: 503 }),
  });

  await assert.rejects(
    () => graph.topology(),
    (error) => error instanceof LWebGraphError && error.code === "HTTP_ERROR",
  );
});
