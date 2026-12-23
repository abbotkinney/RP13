"""Unified RP13 runtime facade with authenticated RP13E admission.

RP13 v1 remains the original 13-byte semantic frame. RP13E is an outer
authenticated profile that admits the unchanged inner frame to this same
StateEngine. No failed protected frame falls back to RP13 v1.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import rp13_codec as codec
from rp13_state_engine import ApplyOutcome, StateEngine
from rp13_protected_types import AuthenticatedFrame, ProtectedSession

PROFILE_RP13_V1 = "rp13-v1"
PROFILE_RP13E = "rp13e"


@dataclass(frozen=True)
class EngineResult:
    profile: str
    accepted: bool
    reason: str
    outcome: ApplyOutcome | None = None
    protected_result: AuthenticatedFrame | None = None
    mnp: dict | None = None


class UnifiedRP13Engine:
    """One semantic engine with explicit v1 and authenticated RP13E admission."""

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
        self._protected: dict[str, RP13EAdapter] = {}
        self._minimum_profile: dict[int, str] = {}

    @property
    def anchor_hash(self) -> int:
        return self.state.anchor_hash

    def register_template(self, template_id: int, slots=(), actions=(),
                          slot_encodings=None, dictionary_id: str | None = None) -> None:
        self.state.register_template(
            template_id, slots=slots, actions=actions,
            slot_encodings=slot_encodings, dictionary_id=dictionary_id,
        )

    def register_dictionary(self, dictionary_id: str, dictionary: Any) -> None:
        self.state.register_dictionary(dictionary_id, dictionary)

    def install_fax_baseline(self, peer_id: int, baseline: bytes) -> None:
        self.state.install_fax_baseline(peer_id, baseline)

    def register_protected_profile(self, profile_id: str, adapter: Any) -> None:
        if profile_id != PROFILE_RP13E:
            raise ValueError("only the reserved rp13e profile is supported")
        from rp13_protected_profile import RP13EAdapter
        if not isinstance(adapter, RP13EAdapter):
            raise TypeError("rp13e requires the concrete authenticated RP13EAdapter")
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
        """Admit one frame; protected profile selection requires a trusted session.

        The engine never infers a profile from frame length. A protected frame
        cannot fall back to v1 after an authentication or replay failure.
        """
        if not isinstance(frame, (bytes, bytearray, memoryview)):
            return EngineResult(profile, False, "malformed_frame")
        raw = bytes(frame)

        if isinstance(peer_context, ProtectedSession):
            peer_id = peer_context.peer_id
            minimum = peer_context.minimum_profile
            if not peer_context.active:
                return EngineResult(profile, False, "protected_session_inactive")
        else:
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
                    "authenticated": False,
                }
                raw = raw[:codec.FRAME_SIZE]
            elif len(raw) != codec.FRAME_SIZE:
                return EngineResult(profile, False, "invalid_v1_frame_length")
            if (raw[0] >> 6) != codec.VERSION_V1:
                return EngineResult(profile, False, "unsupported_v1_version")
            decoded_v1 = codec.decode(raw, strict=False)
            if decoded_v1 is None:
                return EngineResult(profile, False, "malformed_v1_frame")
            claimed_peer_id = decoded_v1.get("node_id")
            if claimed_peer_id is None and decoded_v1["opcode"] == codec.OP_WEB_ACTION:
                claimed_peer_id = decoded_v1.get("sender_id")
            if claimed_peer_id is not None:
                if peer_id is not None and claimed_peer_id != peer_id:
                    return EngineResult(profile, False, "v1_sender_identity_mismatch")
                claimed_minimum = self._minimum_profile.get(
                    claimed_peer_id, PROFILE_RP13_V1
                )
                if self._PROFILE_RANK[profile] < self._PROFILE_RANK[claimed_minimum]:
                    return EngineResult(profile, False, "profile_below_peer_minimum")
            elif decoded_v1["opcode"] == codec.OP_WEB_PATCH:
                owners = [
                    page for page in self.state.pages.values()
                    if page.page_id == decoded_v1["page_id"]
                ]
                if len(owners) == 1:
                    owner_minimum = self._minimum_profile.get(
                        owners[0].node_id, PROFILE_RP13_V1
                    )
                    if self._PROFILE_RANK[profile] < self._PROFILE_RANK[owner_minimum]:
                        return EngineResult(profile, False, "profile_below_peer_minimum")
            outcome = self.state.apply_frame(raw, now_ms, peer_context)
            return EngineResult(
                profile, outcome.applied, outcome.reason.value,
                outcome=outcome, mnp=mnp,
            )

        adapter = self._protected.get(profile)
        if adapter is None:
            return EngineResult(profile, False, "protected_profile_not_installed")
        if not isinstance(peer_context, ProtectedSession):
            return EngineResult(profile, False, "protected_session_required")
        try:
            admitted = adapter.verify_and_admit(raw, peer_context)
        except Exception:
            # Fail closed without leaking parser or authentication internals.
            return EngineResult(profile, False, "protected_profile_rejected")
        if not isinstance(admitted, AuthenticatedFrame):
            return EngineResult(profile, False, "protected_profile_rejected")
        if (
            admitted.peer_id != peer_context.peer_id
            or admitted.local_id != peer_context.local_id
            or admitted.key_epoch != peer_context.key_epoch
        ):
            return EngineResult(profile, False, "protected_identity_binding_failed")

        decoded = codec.decode(admitted.inner_frame, strict=False)
        if decoded is None:
            return EngineResult(profile, False, "protected_inner_frame_invalid")
        claimed_node = decoded.get("node_id")
        if claimed_node is not None and claimed_node != admitted.peer_id:
            return EngineResult(profile, False, "protected_sender_identity_mismatch")
        if decoded["opcode"] == codec.OP_WEB_ACTION:
            if decoded["sender_id"] != admitted.peer_id:
                return EngineResult(profile, False, "protected_sender_identity_mismatch")
        if decoded["opcode"] == codec.OP_WEB_PATCH:
            owners = [
                page for page in self.state.pages.values()
                if page.page_id == decoded["page_id"]
            ]
            if len(owners) != 1 or owners[0].node_id != admitted.peer_id:
                return EngineResult(profile, False, "protected_page_owner_mismatch")

        # Authentication and replay admission precede the one canonical
        # semantic state machine. MNP remains metadata, not a second decoder.
        outcome = self.state.apply_frame(
            admitted.inner_frame, now_ms, {"node_id": admitted.peer_id}
        )
        protected_mnp = (
            {**admitted.mnp, "authenticated": True} if admitted.mnp else None
        )
        return EngineResult(
            profile, outcome.applied, outcome.reason.value,
            outcome=outcome, protected_result=admitted, mnp=protected_mnp,
        )

    def snapshot(self) -> dict:
        """Return the deterministic semantic state owned by the CPU reference."""
        return self.state.state_digest()
