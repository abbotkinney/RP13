"""RPJ v1 binding: carry RP-13 base frames and 14-byte RP-13+MNP packets.

Frame bytes remain authoritative. This module validates the JSON edge and
never reconstructs a frame from JSON fields.
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import time
from dataclasses import dataclass
from typing import Mapping

import rp13_codec as codec


MAX_FRAMES = 16
MAX_CLOCK_SKEW_S = 300
MAX_BODY_BYTES = 16 * 1024


class RPJError(ValueError):
    def __init__(self, message: str, status: int = 400):
        super().__init__(message)
        self.status = status


@dataclass(frozen=True)
class ValidatedEnvelope:
    timestamp: int
    frames: tuple[bytes, ...]
    node_id: int | None
    expires_at: int | None
    envelope_id: str
    correlation_id: str | None
    signed: bool


def _origin(frame: bytes) -> int | None:
    decoded = (codec.decode_mnp(frame, strict=False)
               if len(frame) == codec.MNP_FRAME_SIZE
               else codec.decode(frame, strict=False))
    if decoded is None:
        raise RPJError("invalid RP-13 frame")
    # Only opcodes whose existing wire layouts carry an origin can be bound.
    return decoded.get("sender_id", decoded.get("node_id"))


def canonical_bytes(timestamp: int, node_id: int | None,
                    expires_at: int | None, frames: tuple[bytes, ...]) -> bytes:
    """Stable signing input. exp is included so a relay cannot extend a lease."""
    encoded = ".".join(base64.b64encode(frame).decode("ascii") for frame in frames)
    fields = ("RPJ1", str(timestamp), str(node_id or 0),
              str(expires_at or 0), encoded)
    return "|".join(fields).encode("ascii")


def envelope_id(timestamp: int, node_id: int | None,
                expires_at: int | None, frames: tuple[bytes, ...]) -> str:
    return hashlib.sha256(canonical_bytes(timestamp, node_id, expires_at, frames)).hexdigest()


def validate_envelope(payload: object, *, now_s: int | None = None,
                      keyring: Mapping[int, bytes] | None = None,
                      require_signature: bool = True) -> ValidatedEnvelope:
    if not isinstance(payload, dict):
        raise RPJError("request must be a JSON object")
    if isinstance(payload.get("rpj"), bool) or payload.get("rpj") != 1:
        raise RPJError("unsupported RPJ version")
    timestamp = payload.get("ts")
    if isinstance(timestamp, bool) or not isinstance(timestamp, int):
        raise RPJError("ts must be an integer")
    now_s = int(time.time()) if now_s is None else int(now_s)
    if abs(now_s - timestamp) > MAX_CLOCK_SKEW_S:
        raise RPJError("timestamp outside accepted clock window", 401)

    encoded_frames = payload.get("f")
    if not isinstance(encoded_frames, list) or not 1 <= len(encoded_frames) <= MAX_FRAMES:
        raise RPJError("f must contain 1..16 Base64 frames")
    frames = []
    for item in encoded_frames:
        if not isinstance(item, str):
            raise RPJError("each frame must be a Base64 string")
        try:
            raw = base64.b64decode(item, validate=True)
        except (ValueError, base64.binascii.Error):
            raise RPJError("frame is not valid Base64") from None
        valid = (codec.decode_mnp(raw, strict=False) if len(raw) == codec.MNP_FRAME_SIZE
                 else codec.decode(raw, strict=False))
        if valid is None:
            raise RPJError("frame must be a valid 13-byte RP-13 or 14-byte RP-13+MNP packet")
        frames.append(raw)
    frames_tuple = tuple(frames)

    node_id = payload.get("n")
    if node_id is not None:
        if isinstance(node_id, bool) or not isinstance(node_id, int) or not 1 <= node_id <= 0xFFFE:
            raise RPJError("n must be a non-reserved node ID")
        for frame in frames_tuple:
            origin = _origin(frame)
            if origin is None or origin != node_id:
                raise RPJError("n does not match a frame origin", 422)

    # The current RP-13 0x22 layout has sender_id + opaque action arguments;
    # it does not contain the service ID claimed by an earlier RPJ draft.
    if "s" in payload:
        raise RPJError("service routing is not defined by the current RP-13 frame layout", 422)

    expires_at = payload.get("exp")
    if expires_at is not None:
        if isinstance(expires_at, bool) or not isinstance(expires_at, int):
            raise RPJError("exp must be an integer")
        if expires_at <= now_s or expires_at <= timestamp:
            raise RPJError("envelope expired", 410)
        if expires_at > now_s + 86400:
            raise RPJError("exp exceeds the 24-hour maximum", 422)

    correlation_id = payload.get("c")
    if correlation_id is not None and (
        not isinstance(correlation_id, str) or len(correlation_id) > 128
    ):
        raise RPJError("c must be a string of at most 128 characters")

    canonical = canonical_bytes(timestamp, node_id, expires_at, frames_tuple)
    expected_id = hashlib.sha256(canonical).hexdigest()
    supplied_id = payload.get("id")
    if supplied_id is not None and (
        not isinstance(supplied_id, str) or
        not hmac.compare_digest(supplied_id, expected_id)
    ):
        raise RPJError("idempotency key mismatch", 422)

    signature = payload.get("sig")
    signed = signature is not None
    if require_signature and not signed:
        raise RPJError("signature required", 401)
    if signed:
        if node_id is None:
            raise RPJError("signed envelopes require n", 401)
        key = (keyring or {}).get(node_id)
        if not isinstance(key, bytes) or len(key) < 32:
            raise RPJError("no trusted signing key for node", 401)
        try:
            supplied = base64.urlsafe_b64decode(signature + "=" * (-len(signature) % 4))
        except (ValueError, TypeError):
            raise RPJError("invalid signature encoding", 401) from None
        expected = hmac.new(key, canonical, hashlib.sha256).digest()
        if not hmac.compare_digest(supplied, expected):
            raise RPJError("signature verification failed", 401)

    return ValidatedEnvelope(
        timestamp, frames_tuple, node_id, expires_at, expected_id,
        correlation_id, signed,
    )


def sign_envelope(*, timestamp: int, node_id: int, frames: list[bytes],
                  key: bytes, expires_at: int | None = None,
                  correlation_id: str | None = None) -> dict:
    """Build an L1 envelope. The caller retains and protects the key."""
    if not isinstance(key, bytes) or len(key) < 32:
        raise ValueError("HMAC key must be at least 32 bytes")
    frames_tuple = tuple(bytes(frame) for frame in frames)
    if not 1 <= len(frames_tuple) <= MAX_FRAMES:
        raise ValueError("frames must contain 1..16 items")
    for frame in frames_tuple:
        valid = (codec.decode_mnp(frame, strict=False) if len(frame) == codec.MNP_FRAME_SIZE
                 else codec.decode(frame, strict=False))
        if valid is None:
            raise ValueError("every frame must be a valid 13-byte RP-13 or 14-byte RP-13+MNP packet")
        if _origin(frame) != node_id:
            raise ValueError("node_id must match every frame origin")
    canonical = canonical_bytes(timestamp, node_id, expires_at, frames_tuple)
    signature = hmac.new(key, canonical, hashlib.sha256).digest()
    result = {
        "rpj": 1, "ts": int(timestamp), "n": int(node_id),
        "f": [base64.b64encode(frame).decode("ascii") for frame in frames_tuple],
        "id": hashlib.sha256(canonical).hexdigest(),
        "sig": base64.urlsafe_b64encode(signature).decode("ascii").rstrip("="),
    }
    if expires_at is not None:
        result["exp"] = int(expires_at)
    if correlation_id is not None:
        result["c"] = correlation_id
    return result


class IdempotencyCache:
    """Bounded TTL cache; duplicate requests never re-apply state changes."""
    def __init__(self, ttl_s: int = 300, capacity: int = 4096):
        if ttl_s <= 0 or capacity <= 0:
            raise ValueError("ttl_s and capacity must be positive")
        self.ttl_s, self.capacity = ttl_s, capacity
        self._items: dict[str, float] = {}

    def seen_or_add(self, key: str, now: float | None = None) -> bool:
        now = time.monotonic() if now is None else now
        expired = [item for item, deadline in self._items.items() if deadline <= now]
        for item in expired:
            del self._items[item]
        if key in self._items:
            return True
        if len(self._items) >= self.capacity:
            oldest = min(self._items, key=self._items.get)
            del self._items[oldest]
        self._items[key] = now + self.ttl_s
        return False


def apply_envelope(envelope: ValidatedEnvelope, engine, *,
                   now_ms: int | None = None) -> list[dict]:
    """Apply validated frames to the existing StateEngine; no new state semantics."""
    now_ms = int(time.monotonic() * 1000) if now_ms is None else int(now_ms)
    results = []
    for index, frame in enumerate(envelope.frames):
        decoded = (codec.decode_mnp(frame, strict=False)
                   if len(frame) == codec.MNP_FRAME_SIZE
                   else codec.decode(frame, strict=False))
        base_frame = frame[:codec.FRAME_SIZE] if len(frame) == codec.MNP_FRAME_SIZE else frame
        if hasattr(engine, "process_frame"):
            result = engine.process_frame(
                base_frame, profile="rp13-v1",
                peer_context=envelope.node_id, now_ms=now_ms,
            )
            outcome = result.outcome
            reason = result.reason
        else:
            result = None
            outcome = engine.apply_frame(base_frame, now_ms, envelope.node_id)
            reason = outcome.reason.value
        item = {"i": index, "o": f"{frame[0] & 0x3F:02x}", "r": reason}
        service_result = getattr(result, "service_result", None)
        if service_result is not None:
            item["service_result"] = {
                "status": service_result.status,
                "request_id": service_result.request_id,
                "payload_b64": base64.b64encode(service_result.payload).decode("ascii"),
                "detail": service_result.detail,
            }
        if decoded is not None and "mnp_bridge" in decoded:
            item["mnp"] = {
                "bridge": decoded["mnp_bridge"], "verb": decoded["mnp_verb"],
                "polarity": decoded["mnp_polarity"], "context": decoded["mnp_context"],
            }
        results.append(item)
    return results
