import test from "node:test";
import assert from "node:assert/strict";
import { resolveCPU } from "../webgpu/rp13-webgpu.js";

const anchors = [{ lat: 339500000, lon: -1185000000 }, { lat: 340000000, lon: -1184000000 }];

test("CPU reference resolves an absolute 13-byte keyframe", () => {
  const frame = new Uint8Array(13), view = new DataView(frame.buffer);
  frame[0] = 0x13;
  view.setInt32(3, 340000000, false);
  view.setInt32(7, -1184000000, false);
  const result = resolveCPU(frame, anchors);
  assert.deepEqual(result, { status: 1, node: 3, lat_e7: 340000000, lon_e7: -1184000000 });
});

test("CPU reference resolves reverse-pointer deltas with RP13 axis order", () => {
  const frame = new Uint8Array(13), view = new DataView(frame.buffer);
  frame[0] = 0x22;
  view.setUint16(1, 1, false);
  view.setInt16(3, -120, false);
  view.setInt16(5, 80, false);
  const result = resolveCPU(frame, anchors);
  assert.deepEqual(result, { status: 2, node: 2, lat_e7: 340000080, lon_e7: -1184000120 });
});

test("CPU reference rejects malformed frames and unknown anchors", () => {
  assert.throws(() => resolveCPU(new Uint8Array(12), anchors), /exactly 13/);
  const frame = new Uint8Array(13); frame[0] = 0x20;
  new DataView(frame.buffer).setUint16(1, 99, false);
  assert.throws(() => resolveCPU(frame, anchors), /Unknown anchor/);
});

test("CPU reference rejects out-of-range reconstructed coordinates", () => {
  const frame = new Uint8Array(13), view = new DataView(frame.buffer);
  frame[0] = 0x20; view.setUint16(1, 0, false); view.setInt16(5, 32767, false);
  const nearPole = [{ lat: 899999000, lon: 0 }];
  assert.throws(() => resolveCPU(frame, nearPole), /out of range/);
});
