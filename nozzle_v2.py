"""Nozzle v2: bounded ingress/egress frame and byte accounting.

The shared bucket is the pre-authentication gate. Authenticated traffic is
additionally charged to its verified node identity. Relayed traffic is charged
to the original sender, never the forwarding relay.
"""
from __future__ import annotations

from dataclasses import dataclass
import threading
from typing import Any


@dataclass(frozen=True)
class NozzleDecision:
    allowed: bool
    reason: str
    identity: int | None
    direction: str
    frames: int
    bytes: int


@dataclass
class _Window:
    start_ms: int
    ingress_frames: int = 0
    ingress_bytes: int = 0
    egress_frames: int = 0
    egress_bytes: int = 0


class NozzleV2:
    def __init__(
        self,
        *,
        window_ms: int = 60_000,
        shared_ingress_frames: int = 64,
        shared_ingress_bytes: int = 65_536,
        shared_egress_frames: int = 64,
        shared_egress_bytes: int = 65_536,
        identity_ingress_frames: int = 120,
        identity_ingress_bytes: int = 262_144,
        identity_egress_frames: int = 120,
        identity_egress_bytes: int = 1_048_576,
        enabled: bool = True,
    ):
        values = (
            window_ms, shared_ingress_frames, shared_ingress_bytes,
            shared_egress_frames, shared_egress_bytes,
            identity_ingress_frames, identity_ingress_bytes,
            identity_egress_frames, identity_egress_bytes,
        )
        if any(isinstance(value, bool) or not isinstance(value, int) or value <= 0 for value in values):
            raise ValueError("Nozzle budgets and window must be positive integers")
        self.window_ms = window_ms
        self.shared_ingress_frames = shared_ingress_frames
        self.shared_ingress_bytes = shared_ingress_bytes
        self.shared_egress_frames = shared_egress_frames
        self.shared_egress_bytes = shared_egress_bytes
        self.identity_ingress_frames = identity_ingress_frames
        self.identity_ingress_bytes = identity_ingress_bytes
        self.identity_egress_frames = identity_egress_frames
        self.identity_egress_bytes = identity_egress_bytes
        self.enabled = bool(enabled)
        self._windows: dict[int | None, _Window] = {}
        self._lock = threading.RLock()

    def set_enabled(self, enabled: bool) -> None:
        if not isinstance(enabled, bool):
            raise TypeError("enabled must be bool")
        with self._lock:
            self.enabled = enabled

    @staticmethod
    def _valid_count(value: int, label: str) -> None:
        if isinstance(value, bool) or not isinstance(value, int) or value < 0:
            raise ValueError(f"{label} must be a non-negative integer")

    def _window(self, identity: int | None, now_ms: int) -> _Window:
        current = self._windows.get(identity)
        if current is None or now_ms - current.start_ms >= self.window_ms:
            current = _Window(now_ms)
            self._windows[identity] = current
        elif now_ms < current.start_ms:
            raise ValueError("Nozzle clock must be monotonic")
        return current

    def charge(
        self,
        direction: str,
        identity: int | None,
        *,
        frames: int,
        byte_count: int,
        now_ms: int,
        relayed_from: int | None = None,
    ) -> NozzleDecision:
        if direction not in ("ingress", "egress"):
            raise ValueError("direction must be ingress or egress")
        self._valid_count(frames, "frames")
        self._valid_count(byte_count, "byte_count")
        self._valid_count(now_ms, "now_ms")
        account_identity = relayed_from if relayed_from is not None else identity
        if account_identity is not None and (
            isinstance(account_identity, bool) or not isinstance(account_identity, int)
            or not 1 <= account_identity <= 0xFFFE
        ):
            raise ValueError("account identity must be a non-reserved node ID")
        with self._lock:
            if not self.enabled:
                return NozzleDecision(False, "NOZZLE_DISABLED", account_identity,
                                      direction, frames, byte_count)
            bucket = self._window(account_identity, now_ms)
            if direction == "ingress":
                bucket.ingress_frames += frames
                bucket.ingress_bytes += byte_count
                if account_identity is None:
                    max_frames, max_bytes = self.shared_ingress_frames, self.shared_ingress_bytes
                else:
                    max_frames, max_bytes = self.identity_ingress_frames, self.identity_ingress_bytes
                used_frames, used_bytes = bucket.ingress_frames, bucket.ingress_bytes
            else:
                bucket.egress_frames += frames
                bucket.egress_bytes += byte_count
                if account_identity is None:
                    max_frames, max_bytes = self.shared_egress_frames, self.shared_egress_bytes
                else:
                    max_frames, max_bytes = self.identity_egress_frames, self.identity_egress_bytes
                used_frames, used_bytes = bucket.egress_frames, bucket.egress_bytes
            allowed = used_frames <= max_frames and used_bytes <= max_bytes
            return NozzleDecision(allowed, "ALLOWED" if allowed else "BUDGET_EXCEEDED",
                                  account_identity, direction, frames, byte_count)

    def admit_ingress(self, identity: int | None, *, frames: int,
                      byte_count: int, now_ms: int,
                      relayed_from: int | None = None) -> NozzleDecision:
        return self.charge("ingress", identity, frames=frames, byte_count=byte_count,
                           now_ms=now_ms, relayed_from=relayed_from)

    def admit_egress(self, identity: int | None, *, frames: int,
                     byte_count: int, now_ms: int,
                     relayed_from: int | None = None) -> NozzleDecision:
        return self.charge("egress", identity, frames=frames, byte_count=byte_count,
                           now_ms=now_ms, relayed_from=relayed_from)

    def snapshot(self) -> dict[str, Any]:
        with self._lock:
            values = {}
            for identity, window in sorted(self._windows.items(), key=lambda item: (-1 if item[0] is None else item[0])):
                key = "unauthenticated" if identity is None else str(identity)
                values[key] = {
                    "window_start_ms": window.start_ms,
                    "ingress_frames": window.ingress_frames,
                    "ingress_bytes": window.ingress_bytes,
                    "egress_frames": window.egress_frames,
                    "egress_bytes": window.egress_bytes,
                }
            return {"enabled": self.enabled, "window_ms": self.window_ms, "identities": values}
