/** Deterministic browser/Node counterpart to the LWeb Scene96 CPU reference. */
export const WIDTH = 80;
export const HEIGHT = 60;
export const FRAME_BYTES = 600;
export const FRAME_COUNT = 96;

function requireInteger(value, label) {
  if (!Number.isSafeInteger(value)) throw new TypeError(label + " must be a safe integer");
}

function bitIsSet(bytes, bit) {
  return (bytes[bit >> 3] & (0x80 >> (bit & 7))) !== 0;
}

function lerpInt(a, b, numerator, denominator) {
  const value = a * (denominator - numerator) + b * numerator;
  return value >= 0
    ? Math.floor((value + denominator / 2) / denominator)
    : -Math.floor((-value + denominator / 2) / denominator);
}

function normalizeSprite(sprite, id) {
  const { width, height } = sprite ?? {};
  requireInteger(width, "sprite width");
  requireInteger(height, "sprite height");
  if (width < 1 || width > WIDTH || height < 1 || height > HEIGHT) {
    throw new RangeError("sprite dimensions must be within the 80x60 canvas");
  }
  const pixels = Uint8Array.from(sprite.pixels ?? []);
  const count = width * height;
  const expected = Math.ceil(count / 8);
  if (pixels.length !== expected) throw new RangeError(`sprite ${id} requires exactly ${expected} packed bytes`);
  const unused = expected * 8 - count;
  if (unused && (pixels.at(-1) & ((1 << unused) - 1))) {
    throw new RangeError("unused low bits in sprite must be zero");
  }
  return Object.freeze({ width, height, pixels });
}

export class Scene96 {
  constructor(baseFramebuffer, sprites, tracks) {
    const base = Uint8Array.from(baseFramebuffer ?? []);
    if (base.length !== FRAME_BYTES) throw new RangeError("base framebuffer must be exactly 600 bytes");
    this.base = base;
    this.sprites = new Map();
    for (const [id, sprite] of Object.entries(sprites ?? {})) {
      this.sprites.set(id, normalizeSprite(sprite, id));
    }
    this.tracks = new Map();
    for (const [id, raw] of Object.entries(tracks ?? {})) {
      if (!id) throw new TypeError("track IDs must be non-empty strings");
      if (!this.sprites.has(raw?.sprite)) throw new RangeError("unknown sprite: " + raw?.sprite);
      const frames = [];
      let previous = -1;
      for (const item of raw.keyframes ?? []) {
        const { frame, x, y } = item;
        requireInteger(frame, "keyframe frame");
        requireInteger(x, "keyframe x");
        requireInteger(y, "keyframe y");
        const visible = item.visible ?? true;
        if (frame < 0 || frame >= FRAME_COUNT || frame <= previous) {
          throw new RangeError("keyframes must have strictly increasing frames in 0..95");
        }
        if (x < -WIDTH || x > WIDTH || y < -HEIGHT || y > HEIGHT || typeof visible !== "boolean") {
          throw new RangeError("keyframe position/visibility violates bounds");
        }
        frames.push(Object.freeze({ frame, x, y, visible }));
        previous = frame;
      }
      if (!frames.length) throw new RangeError("track " + id + " needs at least one keyframe");
      this.tracks.set(id, Object.freeze({ sprite: raw.sprite, keyframes: Object.freeze(frames) }));
    }
  }

  sample(keyframes, frame) {
    if (frame <= keyframes[0].frame) {
      const k = keyframes[0];
      return [k.x, k.y, k.visible];
    }
    for (let i = 0; i < keyframes.length - 1; i += 1) {
      const left = keyframes[i];
      const right = keyframes[i + 1];
      if (frame === right.frame) return [right.x, right.y, right.visible];
      if (frame < right.frame) {
        const span = right.frame - left.frame;
        const offset = frame - left.frame;
        return [
          lerpInt(left.x, right.x, offset, span),
          lerpInt(left.y, right.y, offset, span),
          left.visible,
        ];
      }
    }
    const last = keyframes.at(-1);
    return [last.x, last.y, last.visible];
  }

  render(frameIndex) {
    requireInteger(frameIndex, "frame index");
    if (frameIndex < 0 || frameIndex >= FRAME_COUNT) throw new RangeError("frame index must be in 0..95");
    const output = this.base.slice();
    for (const id of [...this.tracks.keys()].sort()) {
      const track = this.tracks.get(id);
      const [x0, y0, visible] = this.sample(track.keyframes, frameIndex);
      if (!visible) continue;
      const sprite = this.sprites.get(track.sprite);
      for (let sy = 0; sy < sprite.height; sy += 1) {
        const dy = y0 + sy;
        if (dy < 0 || dy >= HEIGHT) continue;
        for (let sx = 0; sx < sprite.width; sx += 1) {
          const dx = x0 + sx;
          if (dx < 0 || dx >= WIDTH) continue;
          if (bitIsSet(sprite.pixels, sy * sprite.width + sx)) {
            const bit = dy * WIDTH + dx;
            output[bit >> 3] |= 0x80 >> (bit & 7);
          }
        }
      }
    }
    return output;
  }

  *renderAll() {
    for (let frame = 0; frame < FRAME_COUNT; frame += 1) yield this.render(frame);
  }
}

/** Convert the packed 1bpp framebuffer to browser-ready RGBA pixels. */
export function framebufferToRGBA(framebuffer, foreground = [0, 255, 0, 255], background = [0, 0, 0, 255]) {
  const bytes = Uint8Array.from(framebuffer ?? []);
  if (bytes.length !== FRAME_BYTES) throw new RangeError("framebuffer must be exactly 600 bytes");
  if (foreground.length !== 4 || background.length !== 4) throw new RangeError("colors must be RGBA tuples");
  const rgba = new Uint8ClampedArray(WIDTH * HEIGHT * 4);
  for (let bit = 0; bit < WIDTH * HEIGHT; bit += 1) {
    const color = bitIsSet(bytes, bit) ? foreground : background;
    const offset = bit * 4;
    for (let channel = 0; channel < 4; channel += 1) rgba[offset + channel] = color[channel];
  }
  return rgba;
}
