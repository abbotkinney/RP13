import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import { makeCodex } from "../codex/codex.js";

const table = JSON.parse(fs.readFileSync(new URL("../codex/codex.json", import.meta.url)));
const V = JSON.parse(fs.readFileSync(new URL("../codex/codex_vectors.json", import.meta.url)));
const C = makeCodex(table);
const hex = u => Buffer.from(u).toString("hex"), bin = h => Uint8Array.from(Buffer.from(h, "hex"));

test("JS and Python compute the same codex digest", async () => assert.equal(await C.digest(), V.digest));

for (const c of V.cases) test(`decode: ${c.name}`, () => {
  const d = C.decode(bin(c.hex));
  assert.deepEqual(d.items.map(i => [i.profile, hex(i.payload)]), c.items);
  assert.equal(d.error, c.error); assert.equal(d.offset, c.offset);
});

for (const c of V.cases.filter(c => c.error === null)) test(`re-encode: ${c.name}`, () => {
  const raw = bin(c.hex), pad = raw[raw.length - 1] === 0 ? raw.length : null;
  assert.equal(hex(C.encode(c.items.map(([p, h]) => [p, bin(h)]), { padTo: pad })), c.hex);
});

test("encode refuses wrong lengths", () => {
  assert.throws(() => C.encode([["rp13-v1", new Uint8Array(12)]]));
  assert.throws(() => C.encode([["pad", new Uint8Array(0)]]));
  assert.throws(() => C.encode([["rp13e", new Uint8Array(41)]]));
  assert.throws(() => C.encode([["rp13e", new Uint8Array(44)]]));
  for (const n of [42, 43]) {
    const batch = C.encode([["rp13e", new Uint8Array(n)]]);
    assert.equal(C.decode(batch).items[0].payload.length, n);
  }
});
