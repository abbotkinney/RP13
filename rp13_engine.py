"""Unified RP13 runtime facade.

Generation-2 RP13 v1 is the implemented wire profile. RP13E names the
protected-profile slot inside this same UnifiedRP13Engine; it is not a second
engine or runtime. The slot remains fail-closed until a reviewed implementation
is registered. No speculative 19-byte format is accepted by default and no
failed protected frame falls back to v1.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Protocol

import rp13_codec as codec
from rp13_state_engine import ApplyOutcome, StateEngine


PROFILE_RP13_V1 = "rp13-v1"
PROFILE_RP13E = "rp13e"


class ProtectedProfileAdapter(Protocol):
    """Deployment-supplied authenticated profile implementation.

    Implementations MUST authenticate, enforce replay/epoch/revocation policy,
    and only then apply the decoded semantic operation. This repository does
    not pretend the experimental RP13E envelope drafts meet that contract.
    """

    def verify_and_process(self, frame: bytes, peer_context: Any) -> Any:
        """Return a result only after successful authentication and admission."""
        ...


@dataclass(frozen=True)
class EngineResult:
    profile: str
    accepted: bool
    reason: str
    outcome: ApplyOutcome | None = None
    protected_result: Any = None
    mnp: dict | None = None
    service_result: Any = None


class UnifiedRP13Engine:
    """One runtime with strict, explicitly selected wire-profile boundaries."""

    _PROFILE_RANK = {PROFILE_RP13_V1: 1, PROFILE_RP13E: 2}

    def __init__(
        self,
        anchors_bin: bytes,
        *,
        peer_lease_ms: int = 45_000,
        page_lease_ms: int = 60_000,
    ) -> None:
        self.state = StateEngine(
            anchors_bin,
            peer_lease_ms=peer_lease_ms,
            page_lease_ms=page_lease_ms,
        )
        self._protected: dict[str, ProtectedProfileAdapter] = {}
        self._minimum_profile: dict[int, str] = {}
        self._anycast_handlers: dict[int, Any] = {}

    @property
    def anchor_hash(self) -> int:
        return self.state.anchor_hash

    def register_template(self, template_id: int, slots=(), actions=(),
                          slot_encodings=None, dictionary_id: str | None = None,
                          action_profiles=None) -> None:
        self.state.register_template(
            template_id, slots=slots, actions=actions,
            slot_encodings=slot_encodings, dictionary_id=dictionary_id,
            action_profiles=action_profiles,
        )

    def register_anycast_service(self, service_id: int, handler) -> None:
        if not callable(handler):
            raise TypeError("Anycast service handler must be callable")
        self.state.register_anycast_service(service_id)
        self._anycast_handlers[service_id] = handler

    def register_dictionary(self, dictionary_id: str, dictionary: Any) -> None:
        self.state.register_dictionary(dictionary_id, dictionary)

    def install_fax_baseline(self, peer_id: int, baseline: bytes) -> None:
        self.state.install_fax_baseline(peer_id, baseline)

    def register_protected_profile(
        self, profile_id: str, adapter: ProtectedProfileAdapter
    ) -> None:
        if profile_id != PROFILE_RP13E:
            raise ValueError("only the reserved rp13e extension point is supported")
        self._protected[profile_id] = adapter

    def require_profile(self, peer_id: int, minimum_profile: str) -> None:
        """Set a local anti-downgrade floor for a transport-authenticated peer."""
        if not 1 <= int(peer_id) <= 0xFFFE:
            raise ValueError("peer_id must be a non-reserved node ID")
        if minimum_profile not in self._PROFILE_RANK:
            raise ValueError("unknown minimum profile")
        self._minimum_profile[int(peer_id)] = minimum_profile

    @staticmethod
    def _peer_id(peer_context: Any) -> int | None:
        if isinstance(peer_context, int):
            return peer_context
        if isinstance(peer_context, dict):
            value = peer_context.get("node_id")
            return value if isinstance(value, int) else None
        value = getattr(peer_context, "node_id", None)
        return value if isinstance(value, int) else None

    def process_frame(
        self,
        frame: bytes,
        *,
        now_ms: int,
        peer_context: Any = None,
        profile: str = PROFILE_RP13_V1,
    ) -> EngineResult:
        """Process one frame. Profile selection comes from trusted session context.

        The engine deliberately does not guess the profile from frame length or
        marker bytes. A v1 frame cannot enter the protected path and a protected
        frame can never fall back to v1 after verification failure.
        """
        if not isinstance(frame, (bytes, bytearray, memoryview)):
            return EngineResult(profile, False, "malformed_frame")
        raw = bytes(frame)
        peer_id = self._peer_id(peer_context)
        minimum = self._minimum_profile.get(peer_id, PROFILE_RP13_V1)
        if profile not in self._PROFILE_RANK:
            return EngineResult(profile, False, "unknown_profile")
        if self._PROFILE_RANK[profile] < self._PROFILE_RANK[minimum]:
            return EngineResult(profile, False, "profile_below_peer_minimum")

        if profile == PROFILE_RP13_V1:
            mnp = None
            if len(raw) == codec.MNP_FRAME_SIZE:
                decoded = codec.decode_mnp(raw, strict=False)
                if decoded is None:
                    return EngineResult(profile, False, "malformed_rp13_mnp_frame")
                mnp = {
                    "bridge": decoded["mnp_bridge"],
                    "verb": decoded["mnp_verb"],
                    "polarity": decoded["mnp_polarity"],
                    "context": decoded["mnp_context"],
                }
                raw = raw[:codec.FRAME_SIZE]
            elif len(raw) != codec.FRAME_SIZE:
                return EngineResult(profile, False, "invalid_v1_frame_length")
            if (raw[0] >> 6) != codec.VERSION_V1:
                return EngineResult(profile, False, "unsupported_v1_version")
            outcome = self.state.apply_frame(raw, now_ms, peer_context)
            if (outcome.applied and outcome.opcode == codec.OP_WEB_ACTION
                    and isinstance(outcome.value, dict)
                    and outcome.value.get("action_profile") == "anycast-action-v1"):
                service_id = outcome.value["anycast_dst_id"]
                handler = self._anycast_handlers.get(service_id)
                if handler is None:
                    return EngineResult(profile, False, "service_handler_not_installed",
                                        outcome=outcome, mnp=mnp)
                try:
                    service_result = handler(
                        sender_id=outcome.value["sender_id"],
                        service_id=service_id,
                        sub_arg=outcome.value["sub_arg"],
                        page_id=outcome.page_id,
                        action_id=outcome.value["action_id"],
                        frame=raw,
                    )
                except Exception:
                    return EngineResult(profile, False, "service_dispatch_failed",
                                        outcome=outcome, mnp=mnp)
                return EngineResult(profile, True, outcome.reason.value,
                                    outcome=outcome, mnp=mnp,
                                    service_result=service_result)
            return EngineResult(
                profile, outcome.applied, outcome.reason.value,
                outcome=outcome, mnp=mnp
            )

        adapter = self._protected.get(profile)
        if adapter is None:
            return EngineResult(profile, False, "protected_profile_not_installed")
        try:
            result = adapter.verify_and_process(raw, peer_context)
        except Exception:
            # Fail closed. Do not leak parser/authentication internals to callers.
            return EngineResult(profile, False, "protected_profile_rejected")
        if result is None or result is False:
            return EngineResult(profile, False, "protected_profile_rejected")
        return EngineResult(profile, True, "accepted", protected_result=result)

    def snapshot(self) -> dict:
        """Return the deterministic semantic state owned by the CPU reference."""
        return self.state.state_digest()
