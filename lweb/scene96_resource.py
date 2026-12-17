"""LWeb Resource Engine adapter for portable, local Scene96 manifests.

The manifest is a content-addressed local resource, not an RP13 wire payload.
RP13 remains 13 bytes; resource distribution and scene playback remain separate.
"""
from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any, Mapping

from lweb_resource_engine import LWebResourceEngine, ResolvePolicy, ResolveResult, ResolveStatus
from lweb.scene96 import FRAME_BYTES, Scene96, Sprite

SCHEMA_ID = "lweb.scene96"
SCHEMA_VERSION = 1
MEDIA_TYPE = "application/vnd.lweb.scene96+json"


class Scene96ResourceError(ValueError):
    pass


@dataclass(frozen=True)
class LoadedScene96:
    scene: Scene96
    resolution: ResolveResult


def register_scene96_schema(engine: LWebResourceEngine) -> None:
    engine.register_schema(SCHEMA_ID, SCHEMA_VERSION)


def encode_scene96_manifest(
    base_framebuffer: bytes,
    sprites: Mapping[str, Sprite],
    tracks: Mapping[str, Mapping],
) -> bytes:
    """Encode a canonical UTF-8 manifest for storage as an LWeb resource."""
    # Reuse the renderer's complete validation before serializing any asset.
    Scene96(base_framebuffer, sprites, tracks)
    body = {
        "version": 1,
        "base_hex": base_framebuffer.hex(),
        "sprites": {
            key: {
                "width": sprite.width,
                "height": sprite.height,
                "pixels_hex": sprite.pixels.hex(),
            }
            for key, sprite in sorted(sprites.items())
        },
        "tracks": {
            key: {
                "sprite": value["sprite"],
                "keyframes": [
                    {
                        "frame": item["frame"],
                        "x": item["x"],
                        "y": item["y"],
                        "visible": item.get("visible", True),
                    }
                    for item in value["keyframes"]
                ],
            }
            for key, value in sorted(tracks.items())
        },
    }
    encoded = json.dumps(body, ensure_ascii=True, sort_keys=True,
                         separators=(",", ":")).encode("utf-8")
    if len(encoded) > 131072:
        raise Scene96ResourceError("Scene96 manifest exceeds 128 KiB")
    return encoded


def publish_scene96_resource(
    engine: LWebResourceEngine,
    *,
    name: str,
    base_framebuffer: bytes,
    sprites: Mapping[str, Sprite],
    tracks: Mapping[str, Mapping],
    revision: int,
    issued_at: int,
    publisher: str,
    dependencies=(),
):
    body = encode_scene96_manifest(base_framebuffer, sprites, tracks)
    register_scene96_schema(engine)
    return engine.publish_local(
        name=name,
        body=body,
        revision=revision,
        media_type=MEDIA_TYPE,
        schema_id=SCHEMA_ID,
        schema_version=SCHEMA_VERSION,
        issued_at=issued_at,
        publisher=publisher,
        dependencies=dependencies,
    )


def load_scene96_resource(
    engine: LWebResourceEngine,
    name: str,
    *,
    now_s: int,
    policy: ResolvePolicy | None = None,
) -> LoadedScene96:
    result = engine.resolve(name, now_s=now_s, policy=policy)
    if result.status not in (ResolveStatus.FOUND_LOCAL_CURRENT, ResolveStatus.FOUND_LOCAL_STALE):
        raise Scene96ResourceError(f"scene resource unavailable: {result.status.value}")
    if result.media_type != MEDIA_TYPE or (result.schema_id, result.schema_version) != (SCHEMA_ID, SCHEMA_VERSION):
        raise Scene96ResourceError("resource does not declare the supported Scene96 schema")
    if len(result.body) > 131072:
        raise Scene96ResourceError("Scene96 manifest exceeds 128 KiB")
    try:
        payload = json.loads(result.body.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise Scene96ResourceError("Scene96 manifest is not valid UTF-8 JSON") from exc
    if (not isinstance(payload, dict) or
            set(payload) != {"version", "base_hex", "sprites", "tracks"} or
            type(payload["version"]) is not int or payload["version"] != 1):
        raise Scene96ResourceError("Scene96 manifest shape or version is unsupported")
    base_hex = payload["base_hex"]
    if not isinstance(base_hex, str) or len(base_hex) != FRAME_BYTES * 2:
        raise Scene96ResourceError("Scene96 base image must encode exactly 600 bytes")
    try:
        base = bytes.fromhex(base_hex)
        raw_sprites = payload["sprites"]
        raw_tracks = payload["tracks"]
        if not isinstance(raw_sprites, dict) or not isinstance(raw_tracks, dict):
            raise Scene96ResourceError("sprites and tracks must be objects")
        sprites = {}
        for key, item in raw_sprites.items():
            if not isinstance(item, dict) or set(item) != {"width", "height", "pixels_hex"}:
                raise Scene96ResourceError("sprite manifest shape is invalid")
            sprites[key] = Sprite(item["width"], item["height"], bytes.fromhex(item["pixels_hex"]))
        scene = Scene96(base, sprites, raw_tracks)
    except (TypeError, ValueError, KeyError) as exc:
        if isinstance(exc, Scene96ResourceError):
            raise
        raise Scene96ResourceError("Scene96 manifest failed deterministic validation") from exc
    return LoadedScene96(scene=scene, resolution=result)
