import test from "node:test";
import assert from "node:assert/strict";
import { equalSecret, parseSnapshot } from "./relay-core.js";

test("host token comparison accepts exact token only", () => {
  assert.equal(equalSecret("a".repeat(40), "a".repeat(40)), true);
  assert.equal(equalSecret("a".repeat(40), "b".repeat(40)), false);
  assert.equal(equalSecret("short", "a".repeat(40)), false);
  assert.equal(equalSecret(null, "a".repeat(40)), false);
});

test("accepts version 1 host snapshot", () => {
  const snapshot = { schema_version: 1, revision: 4, nodes: [], links: [], observations: [] };
  assert.deepEqual(parseSnapshot(JSON.stringify(snapshot)), snapshot);
});

test("rejects malformed or oversized topology snapshots", () => {
  assert.throws(() => parseSnapshot("{"), /JSON|position/i);
  assert.throws(() => parseSnapshot(JSON.stringify({ schema_version: 2, revision: 0, nodes: [], links: [], observations: [] })), /schema/i);
  assert.throws(() => parseSnapshot("x".repeat(2 * 1024 * 1024 + 1)), /2 MiB/i);
});
