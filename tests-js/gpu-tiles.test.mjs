import test from "node:test";
import assert from "node:assert/strict";
import { tileQuadVertices } from "../webgpu/gpu-tile-layer.js";

test("GPU tile quad maps pixel bounds to clip space with top-left UV origin", () => {
  const v = tileQuadVertices(0, 0, 256, 256, 512, 512);
  assert.deepEqual(Array.from(v), [
    -1,1,0,0, 0,1,1,0, -1,0,0,1,
    -1,0,0,1, 0,1,1,0, 0,0,1,1
  ]);
});

test("GPU tile quad positions correctly offset tiles in the viewport", () => {
  const v = tileQuadVertices(256, 256, 256, 256, 512, 512);
  assert.deepEqual(Array.from(v), [
    0,0,0,0, 1,0,1,0, 0,-1,0,1,
    0,-1,0,1, 1,0,1,0, 1,-1,1,1
  ]);
});

test("GPU tile quad rejects invalid dimensions", () => {
  assert.throws(() => tileQuadVertices(0, 0, 256, 256, 0, 512), /finite and positive/);
  assert.throws(() => tileQuadVertices(0, 0, -1, 256, 512, 512), /finite and positive/);
});
