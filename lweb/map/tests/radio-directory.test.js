import test from "node:test";
import assert from "node:assert/strict";
import { buildRadioDirectoryBundle, RADIO_DIRECTORY_SOURCE } from "../radio-directory.js";
import { normalizeNode, normalizeLink, deriveNetworkState } from "../map-model.js";

test("West LA amateur-radio directory is explicit discovery, not live membership", () => {
  const bundle = buildRadioDirectoryBundle({ now: 1_800_000_000_000 });
  assert.equal(bundle.source.id, RADIO_DIRECTORY_SOURCE.id);
  assert.equal(bundle.nodes.length, 5);
  assert.equal(bundle.links.length, 3);
  const nodes = bundle.nodes.map(normalizeNode);
  for (const node of nodes) {
    assert.equal(node.authorization, "not-authorized");
    assert.equal(node.membership, "unknown");
    assert.equal(deriveNetworkState(node), "discovered");
    assert.equal(node.evidence, "declared");
  }
});

test("N6GLA listing retains published frequency and site provenance", () => {
  const bundle = buildRadioDirectoryBundle({ now: 1_800_000_000_000 });
  const repeater = normalizeNode(bundle.nodes.find(node => node.id === "external:ham:n6gla"));
  assert.equal(repeater.lat, 34.06060);
  assert.equal(repeater.lon, -118.46300);
  assert.equal(repeater.metadata.outputMHz, 447.320);
  assert.equal(repeater.metadata.inputMHz, 442.320);
  assert.equal(repeater.metadata.toneHz, 103.5);
  assert.equal(repeater.metadata.notLiveTelemetry, true);
  assert.equal(repeater.transports[0], "rf");
});

test("published community relationships are directory edges, not verified RF paths", () => {
  const bundle = buildRadioDirectoryBundle({ now: 1_800_000_000_000 });
  const links = bundle.links.map(normalizeLink);
  assert.ok(links.every(link => link.state === "discovered"));
  assert.ok(links.every(link => link.authorization === "not-authorized"));
  assert.ok(links.some(link => link.kind === "published-meeting-location"));
  assert.ok(links.some(link => link.kind === "published-repeater-use"));
});

test("433.775 MHz LoRa APRS candidate is mapped as a stale directory record", () => {
  const bundle = buildRadioDirectoryBundle({ now: Date.UTC(2026, 11, 17) });
  const node = normalizeNode(bundle.nodes.find(item => item.id === "external:ham:kf6yqv-10"));
  assert.equal(node.lat, 34.26);
  assert.equal(node.lon, -118.59);
  assert.equal(node.metadata.frequencyMHz, 433.775);
  assert.equal(node.metadata.bandwidthKHz, 125);
  assert.equal(node.metadata.spreadingFactor, 7);
  assert.equal(node.availability, "stale-directory-observation");
  assert.equal(node.metadata.lastPositionAt, "2026-10-24T18:36:09Z");
  assert.ok(node.metadata.lastPositionAgeDaysAtBuild >= 50);
  assert.equal(node.authorization, "not-authorized");
  assert.equal(node.evidence, "declared");
});
