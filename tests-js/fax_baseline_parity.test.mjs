import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import { StateEngine } from "../rp13_state_engine.js";

const V = JSON.parse(fs.readFileSync(new URL("../conformance/fax_baseline_vectors.json", import.meta.url)));
const frame = (op, body) => Uint8Array.from(Buffer.from(op + body, "hex"));

for (const s of V.sequences) test(`fax baseline: ${s.name}`, () => {
  const e = new StateEngine(new Uint8Array(8)); let peer = null;
  const got = s.steps.map(([op, body], i) => { const f = frame(op, body); if (f[0] === 1) peer = (f[1] << 8) | f[2];
    return e.apply(f, i * 10, [0x11, 0x12].includes(f[0]) ? peer : null).reason; });
  assert.deepEqual(got, s.expect);
});

test("a stateless snapshot (HELLO + 60 rows) rebuilds the image with no host setup", () => {
  const img = new Uint8Array(600).map((_, i) => (i * 37 + 11) & 255), e = new StateEngine(new Uint8Array(8));
  assert.equal(e.apply(frame("01", "002a00060000000000000000"), 0).reason, "APPLIED");
  for (let r = 0; r < 60; r++) {
    const f = new Uint8Array(13); f[0] = 0x12; f[1] = r >> 8; f[2] = r & 255; f.set(img.slice(r * 10, r * 10 + 10), 3);
    assert.equal(e.apply(f, 1 + r, 42).reason, "APPLIED");
  }
  assert.deepEqual(e.fax.get(42), img);
});

test("an explicitly installed baseline still needs advertised FAX capability, and is never overwritten", () => {
  const e = new StateEngine(new Uint8Array(8)), base = new Uint8Array(600).fill(0xAA);
  e.apply(frame("01", "000700000000000000000000"), 0); e.installFaxBaseline(7, base);
  assert.equal(e.apply(frame("12", "0000ff000000000000000000"), 1, 7).reason, "DROP_PREREQ_MISMATCH");
  const e2 = new StateEngine(new Uint8Array(8)); e2.installFaxBaseline(8, base);
  e2.apply(frame("01", "000800040000000000000000"), 0);
  assert.equal(e2.fax.get(8)[0], 0xAA);
});
