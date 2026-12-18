import test from "node:test";
import assert from "node:assert/strict";
import { fromAPRSResource, APRS_MAP_SOURCE } from "../adapters/aprs.js";
import { normalizeNode } from "../map-model.js";
import { LWebMapEngine } from "../map-engine.js";

const fixture = {
  schema: "lweb.aprs.position.v1",
  station: "KF6YQV-10",
  destination: "APLRG1",
  path: ["TCPIP*"],
  latitude: 34.26,
  longitude: -118.59,
  symbol_table: "/",
  symbol: ">",
  comment: "LoRa iGate",
  raw_packet: "KF6YQV-10>APLRG1,TCPIP*:!3415.60N/11835.40W>LoRa iGate",
  feed: "APRS-IS",
  received_at: 1800000000,
  source_verification: "unverified-aprs-is"
};

test("APRS resource becomes a declared discovery node, never an authorized peer", () => {
  const bundle = fromAPRSResource(fixture);
  assert.equal(bundle.nodes.length, 1);
  const node = normalizeNode(bundle.nodes[0]);
  assert.equal(node.id, "external:aprs:KF6YQV-10");
  assert.equal(node.lat, 34.26);
  assert.equal(node.lon, -118.59);
  assert.equal(node.evidence, "declared");
  assert.equal(node.trust, "unverified-aprs-is");
  assert.equal(node.authorization, "not-authorized");
  assert.equal(node.networkState, "discovered");
  assert.equal(bundle.observations[0].kind, "feed-position-report");
  assert.equal(APRS_MAP_SOURCE.id, "aprs-is-resource-feed");
});

test("map engine can import one APRS resource without replacing other sources", () => {
  const engine = new LWebMapEngine();
  engine.importBundle({ nodes: [{ id: "local:test", label: "Local", lat: null, lon: null }], links: [] });
  engine.importAPRSResource(fixture);
  const snapshot = engine.snapshot();
  assert.ok(snapshot.nodes.some(node => node.id === "local:test"));
  assert.ok(snapshot.nodes.some(node => node.id === "external:aprs:KF6YQV-10"));
});

test("APRS resource schema, trust marker, and coordinates are checked", () => {
  assert.throws(() => fromAPRSResource({ ...fixture, schema: "other" }), /schema/);
  assert.throws(() => fromAPRSResource({ ...fixture, source_verification: "verified" }), /trust marker/);
  assert.throws(() => fromAPRSResource({ ...fixture, latitude: 91 }), /coordinates/);
});
