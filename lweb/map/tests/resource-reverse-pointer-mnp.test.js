import test from "node:test";
import assert from "node:assert/strict";
import { LWebMapEngine } from "../map-engine.js";

const makeBundle = () => ({
  schema: "lweb.mnp/1",
  version: 1,
  nodes: [
    {
      id: "a".repeat(64),
      label: "lweb://venice/shared/config",
      kind: "lweb-resource",
      metadata: {
        rid: "a".repeat(64),
        canonical_name: "lweb://venice/shared/config",
        resource_pointer: true,
      },
    },
    {
      id: "b".repeat(64),
      label: "lweb://venice/apps/dashboard",
      kind: "lweb-resource",
      metadata: {
        rid: "b".repeat(64),
        canonical_name: "lweb://venice/apps/dashboard",
        resource_pointer: true,
      },
    },
  ],
  links: [{
    id: "reverse:" + "a".repeat(64) + ":" + "b".repeat(64),
    from: "a".repeat(64),
    to: "b".repeat(64),
    directed: true,
    kind: "resource-reverse-pointer",
    evidence: "declared",
    metadata: {
      dependency_rid: "a".repeat(64),
      dependent_rid: "b".repeat(64),
      meaning: "referenced-resource-to-dependent-resource",
    },
  }],
  observations: [],
});

test("JavaScript MNP adapter preserves reverse-pointer identity and direction", () => {
  const map = new LWebMapEngine();
  const snapshot = map.importMNP(makeBundle(), { nowMs: 2000 });
  const dependency = snapshot.nodes.find(n => n.id === "mnp:" + "a".repeat(64));
  const dependent = snapshot.nodes.find(n => n.id === "mnp:" + "b".repeat(64));
  const pointer = snapshot.links.find(l => l.kind === "resource-reverse-pointer");

  assert.equal(snapshot.mnp.accepted, true);
  assert.equal(dependency.metadata.canonical_name, "lweb://venice/shared/config");
  assert.equal(dependent.metadata.canonical_name, "lweb://venice/apps/dashboard");
  assert.equal(pointer.from, dependency.id);
  assert.equal(pointer.to, dependent.id);
  assert.equal(pointer.directed, true);
  assert.equal(pointer.evidence, "declared");
  assert.equal(pointer.authorization, "not-authorized");
  assert.equal(map.route(dependency.id, dependent.id, 2000), null);
  assert.equal(map.route(dependent.id, dependency.id, 2000), null);
});
