import test from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import {
  resolveRLinkBase,
  validatePublicSummary,
} from "../lweb/rlink-public-panel.js";

const validSummary = () => ({
  schema: "rlink-public-summary/1",
  privacy: "aggregate-only",
  gateway_count: 4,
  online_gateway_count: 3,
  observed_node_count: 17,
  traffic_1m: { rx_bytes: 1200, tx_bytes: 900 },
  traffic_5m: { rx_bytes: 5000, tx_bytes: 4200 },
  traffic_60m: { rx_bytes: 60000, tx_bytes: 51000 },
  generated_at: "2026-12-25T22:00:00Z",
});

test("public summary validator returns only approved aggregate fields", () => {
  const summary = validatePublicSummary(validSummary());
  assert.equal(summary.gateway_count, 4);
  assert.equal(summary.online_gateway_count, 3);
  assert.equal(summary.observed_node_count, 17);
  assert.deepEqual(summary.traffic_1m, { rx_bytes: 1200, tx_bytes: 900 });
  assert.deepEqual(Object.keys(summary).sort(), [
    "gateway_count", "generated_at", "observed_node_count",
    "online_gateway_count", "traffic_1m", "traffic_5m", "traffic_60m",
  ]);
});

test("public summary rejects private inventory and unexpected top-level fields", () => {
  const data = validSummary();
  data.nodes = [{ node_id: 42, route: "private" }];
  assert.throws(() => validatePublicSummary(data), /non-public fields/);
});

test("public summary rejects invalid counts, traffic keys, and timestamps", () => {
  for (const mutate of [
    data => { data.online_gateway_count = 5; },
    data => { data.observed_node_count = -1; },
    data => { data.traffic_1m = { node_42: 100 }; },
    data => { data.traffic_5m = { rx_bytes: -1 }; },
    data => { data.generated_at = "not-a-date"; },
  ]) {
    const data = validSummary();
    mutate(data);
    assert.throws(() => validatePublicSummary(data));
  }
});

test("R-LINK API base requires HTTPS except for loopback development", () => {
  assert.equal(resolveRLinkBase("/rlink", "https://example.test/page"), "https://example.test/rlink");
  assert.equal(resolveRLinkBase("http://localhost:8766/rlink", "https://example.test/page"),
    "http://localhost:8766/rlink");
  assert.throws(() => resolveRLinkBase("http://example.test/rlink", "https://example.test/page"), /HTTPS/);
  assert.throws(() => resolveRLinkBase("https://user:secret@example.test", "https://example.test/page"), /credentials/);
  assert.throws(() => resolveRLinkBase("https://example.test/rlink?token=x", "https://example.test/page"), /query/);
});

test("both browser pages load the same aggregate-only panel and never open SSE", () => {
  for (const path of ["../lweb13.html", "../lora_web.html"]) {
    const html = readFileSync(new URL(path, import.meta.url), "utf8");
    assert.match(html, /id="rlink-panel"/);
    assert.match(html, /rlink-public-panel\.js/);
    assert.doesNotMatch(html, /new EventSource\(|\/api\/v1\/events/);
  }
  const source = readFileSync(new URL("../lweb/rlink-public-panel.js", import.meta.url), "utf8");
  assert.match(source, /method: "GET"/);
  assert.match(source, /credentials: "omit"/);
  assert.match(source, /redirect: "error"/);
  assert.doesNotMatch(source, /EventSource|\/api\/v1\/events/);
});
