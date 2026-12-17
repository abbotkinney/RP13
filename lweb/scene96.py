"""Deterministic 96-frame, 80x60, 1bpp local scene renderer.

Scene data is provisioned locally. RP13 carries admitted state changes; it does
not carry 96 full images or acquire a new opcode. Sprite pixels are packed
row-major, most-significant bit first. Sprite zero bits are transparent.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Iterable, Mapping

WIDTH = 80
HEIGHT = 60
FRAME_BYTES = WIDTH * HEIGHT // 8
FRAME_COUNT = 96


@dataclass(frozen=True)
class Sprite:
    width: int
    height: int
    pixels: bytes

    def __post_init__(self) -> None:
        if (not isinstance(self.width, int) or isinstance(self.width, bool) or
                not isinstance(self.height, int) or isinstance(self.height, bool)):
            raise ValueError("sprite dimensions must be integers")
        if not 1 <= self.width <= WIDTH or not 1 <= self.height <= HEIGHT:
            raise ValueError("sprite dimensions must be within the 80x60 canvas")
        expected = (self.width * self.height + 7) // 8
        if not isinstance(self.pixels, bytes) or len(self.pixels) != expected:
            raise ValueError(f"sprite requires exactly {expected} packed bytes")
        unused = expected * 8 - self.width * self.height
        if unused and self.pixels[-1] & ((1 << unused) - 1):
            raise ValueError("unused low bits in sprite must be zero")

    def is_set(self, x: int, y: int) -> bool:
        bit = y * self.width + x
        return bool(self.pixels[bit >> 3] & (0x80 >> (bit & 7)))


def _lerp_int(a: int, b: int, numerator: int, denominator: int) -> int:
    """Integer linear interpolation, rounded half away from zero."""
    value_num = a * (denominator - numerator) + b * numerator
    if value_num >= 0:
        return (value_num + denominator // 2) // denominator
    return -((-value_num + denominator // 2) // denominator)


class Scene96:
    """Render a bounded, deterministic 96-frame local animation.

    A track is a mapping with a sprite ID and keyframes. Each keyframe has
    frame, x, y and optional visible (default true). Positions interpolate
    linearly; visibility is held from the preceding keyframe. Tracks render
    in ascending track ID order, making overlap behavior deterministic.
    """

    def __init__(
        self,
        base_framebuffer: bytes,
        sprites: Mapping[str, Sprite],
        tracks: Mapping[str, Mapping],
    ) -> None:
        if not isinstance(base_framebuffer, bytes) or len(base_framebuffer) != FRAME_BYTES:
            raise ValueError("base framebuffer must be exactly 600 bytes")
        if not isinstance(sprites, Mapping) or not isinstance(tracks, Mapping):
            raise TypeError("sprites and tracks must be mappings")
        self.base = base_framebuffer
        self.sprites = dict(sprites)
        if any(not isinstance(key, str) or not key for key in self.sprites):
            raise ValueError("sprite IDs must be non-empty strings")
        if any(not isinstance(value, Sprite) for value in self.sprites.values()):
            raise TypeError("sprite values must be Sprite instances")
        self.tracks = {}
        for track_id, raw in tracks.items():
            if not isinstance(track_id, str) or not track_id:
                raise ValueError("track IDs must be non-empty strings")
            if not isinstance(raw, Mapping):
                raise TypeError("track definitions must be mappings")
            sprite_id = raw.get("sprite")
            if sprite_id not in self.sprites:
                raise ValueError(f"unknown sprite: {sprite_id}")
            keyframes = list(raw.get("keyframes", ()))
            if not keyframes:
                raise ValueError(f"track {track_id} needs at least one keyframe")
            normalized = []
            previous_frame = -1
            for item in keyframes:
                frame = item.get("frame")
                x, y = item.get("x"), item.get("y")
                visible = item.get("visible", True)
                if (not isinstance(frame, int) or isinstance(frame, bool) or
                        not 0 <= frame < FRAME_COUNT or frame <= previous_frame):
                    raise ValueError("keyframes must have strictly increasing frames in 0..95")
                if (not isinstance(x, int) or isinstance(x, bool) or
                        not isinstance(y, int) or isinstance(y, bool) or
                        not isinstance(visible, bool)):
                    raise ValueError("keyframe x/y must be integers and visible must be boolean")
                if not -WIDTH <= x <= WIDTH or not -HEIGHT <= y <= HEIGHT:
                    raise ValueError("keyframe position exceeds clipping bounds")
                normalized.append((frame, x, y, visible))
                previous_frame = frame
            self.tracks[track_id] = (sprite_id, tuple(normalized))

    @staticmethod
    def _sample(keyframes: tuple, frame: int) -> tuple[int, int, bool]:
        if frame <= keyframes[0][0]:
            return keyframes[0][1], keyframes[0][2], keyframes[0][3]
        for left, right in zip(keyframes, keyframes[1:]):
            if frame == right[0]:
                return right[1], right[2], right[3]
            if frame < right[0]:
                lf, lx, ly, lv = left
                rf, rx, ry, _rv = right
                span = rf - lf
                offset = frame - lf
                return (
                    _lerp_int(lx, rx, offset, span),
                    _lerp_int(ly, ry, offset, span),
                    lv,
                )
        _f, x, y, visible = keyframes[-1]
        return x, y, visible

    @staticmethod
    def _set_pixel(framebuffer: bytearray, x: int, y: int) -> None:
        bit = y * WIDTH + x
        framebuffer[bit >> 3] |= 0x80 >> (bit & 7)

    def render(self, frame_index: int) -> bytes:
        if not isinstance(frame_index, int) or isinstance(frame_index, bool) or not 0 <= frame_index < FRAME_COUNT:
            raise ValueError("frame index must be an integer in 0..95")
        output = bytearray(self.base)
        for track_id in sorted(self.tracks):
            sprite_id, keyframes = self.tracks[track_id]
            x0, y0, visible = self._sample(keyframes, frame_index)
            if not visible:
                continue
            sprite = self.sprites[sprite_id]
            for sy in range(sprite.height):
                dy = y0 + sy
                if not 0 <= dy < HEIGHT:
                    continue
                for sx in range(sprite.width):
                    dx = x0 + sx
                    if 0 <= dx < WIDTH and sprite.is_set(sx, sy):
                        self._set_pixel(output, dx, dy)
        return bytes(output)

    def render_all(self) -> Iterable[bytes]:
        """Yield all 96 frames in playback order without retaining the sequence."""
        for frame_index in range(FRAME_COUNT):
            yield self.render(frame_index)
