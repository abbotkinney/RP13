import test from "node:test";
import assert from "node:assert/strict";
import { FRAME_COUNT, FRAME_BYTES, Scene96, framebufferToRGBA } from "../lweb/scene96.js";

const bit = (frame, x, y) => {
  const index = y * 80 + x;
  return Boolean(frame[index >> 3] & (0x80 >> (index & 7)));
};

test("Scene96 renders 96 interpolated frames with Python-compatible packed pixels", () => {
  const scene = new Scene96(new Uint8Array(FRAME_BYTES), {
    cursor: { width: 2, height: 2, pixels: [0x90] },
  }, {
    cursorTrack: { sprite: "cursor", keyframes: [
      { frame: 0, x: 0, y: 0 },
      { frame: 95, x: 10, y: 0 },
    ] },
  });
  const frames = [...scene.renderAll()];
  assert.equal(frames.length, FRAME_COUNT);
  assert.equal(bit(frames[0], 0, 0), true);
  assert.equal(bit(frames[48], 5, 0), true);
  assert.equal(bit(frames[95], 10, 0), true);
  assert.equal(bit(frames[95], 0, 0), false);
});

test("visibility changes take effect at the exact keyframe", () => {
  const scene = new Scene96(new Uint8Array(FRAME_BYTES), {
    marker: { width: 1, height: 1, pixels: [0x80] },
  }, {
    marker: { sprite: "marker", keyframes: [
      { frame: 0, x: 4, y: 4, visible: true },
      { frame: 20, x: 4, y: 4, visible: false },
    ] },
  });
  assert.equal(bit(scene.render(19), 4, 4), true);
  assert.equal(bit(scene.render(20), 4, 4), false);
});

test("RGBA adapter expands exactly 80x60 pixels", () => {
  const frame = new Uint8Array(FRAME_BYTES);
  frame[0] = 0x80;
  const rgba = framebufferToRGBA(frame);
  assert.equal(rgba.length, 80 * 60 * 4);
  assert.deepEqual([...rgba.slice(0, 4)], [0, 255, 0, 255]);
  assert.deepEqual([...rgba.slice(4, 8)], [0, 0, 0, 255]);
});
