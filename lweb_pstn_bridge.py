"""PSTN/T.30 ingress adapter for LWeb.

Consumes already-decoded RP13 v1 frames from a trusted modem/T.30 driver.
It does not implement a modem, T.30 state machine, SIP trunk or webhook client.
"""
from __future__ import annotations
from dataclasses import dataclass
import re
from typing import Any, Callable, Iterable

import rp13_codec as codec
from lweb_resource_engine import ResolvePolicy, ResolveResult, ResolveStatus


class PSTNBridgeError(ValueError):
    """A PSTN bridge request failed validation or admission."""


@dataclass(frozen=True)
class CallbackPeer:
    node_id: int
    callback_number: str
    baseline: bytes
    baseline_cid: str


@dataclass(frozen=True)
class DnisAction:
    dnis: str
    page_id: int
    button_id: int
    sender_id: int


@dataclass(frozen=True)
class PSTNSessionResult:
    node_id: int
    accepted_frames: int
    applied_rows: int
    row_ids: tuple[int, ...]
    baseline_cid: str
    reconstructed_cid: str
    receipt: dict[str, Any]
    poll_response: ResolveResult | None


class PSTNFaxBridgeAdapter:
    """Host-side adapter; PSTN signalling and identity verification are injected."""

    _PHONE = re.compile(r"\+[1-9][0-9]{7,14}\Z")
    _DIGITS = re.compile(r"[0-9]{1,20}\Z")
    _DNIS = re.compile(r"[0-9]{3,20}\Z")

    def __init__(
        self,
        map_runtime: Any,
        *,
        callback_verifier: Callable[[int, Any, Any], bool] | None = None,
        dnis_authorizer: Callable[[str, Any], bool] | None = None,
    ):
        if map_runtime is None or not callable(getattr(map_runtime, "process_frame", None)):
            raise TypeError("map_runtime must expose process_frame")
        if getattr(map_runtime, "resource_engine", None) is None:
            raise TypeError("map_runtime must have an attached LWebResourceEngine")
        self.runtime = map_runtime
        self.rp13 = map_runtime.rp13_engine
        self.resources = map_runtime.resource_engine
        self.callback_verifier = callback_verifier
        self.dnis_authorizer = dnis_authorizer
        self.callback_directory: dict[int, CallbackPeer] = {}
        self.sep_mailboxes: dict[str, tuple[str, Callable[[str | None, Any], bool] | None]] = {}
        self.dnis_actions: dict[str, DnisAction] = {}

    @staticmethod
    def classify_ring_cadence(segments_ms: Iterable[int], *, tolerance: float = 0.25) -> str:
        """Classify alternating ring-envelope ON/OFF durations, not 20-Hz AC cycles.

        Patterns: single=[ON,OFF], double=[ON,OFF,ON], triple=[ON,OFF,ON,OFF,ON].
        A hardware ring detector must provide the measured envelope timings.
        """
        values = list(segments_ms)
        if not 0 < tolerance < 1 or any(
            isinstance(v, bool) or not isinstance(v, int) or v <= 0 for v in values
        ):
            raise PSTNBridgeError("ring timings must be positive integer milliseconds")
        patterns = {
            "WAKE_FAX_CUSTODY": (2000, 4000),
            "WAKE_GHOST_SDR_RENDEZVOUS": (800, 400, 800),
            "WAKE_BASELINE_RESYNC": (400, 400, 400, 400, 400),
        }
        for action, expected in patterns.items():
            if len(values) == len(expected) and all(
                abs(actual - target) <= target * tolerance
                for actual, target in zip(values, expected)
            ):
                return action
        return "IGNORE_UNKNOWN_CADENCE"

    def register_callback_peer(self, node_id: int, phone_number: str, baseline: bytes) -> CallbackPeer:
        if isinstance(node_id, bool) or not isinstance(node_id, int) or not 1 <= node_id <= 0xFFFE:
            raise PSTNBridgeError("node_id must be in 1..65534")
        if not isinstance(phone_number, str) or not self._PHONE.fullmatch(phone_number):
            raise PSTNBridgeError("callback number must be E.164 (+ followed by 8..15 digits)")
        raw = bytes(baseline)
        if len(raw) != 600:
            raise PSTNBridgeError("FAX baseline must be exactly 600 bytes")
        entry = CallbackPeer(node_id, phone_number, raw, self.resources.cid_for(raw))
        self.callback_directory[node_id] = entry
        self.rp13.install_fax_baseline(node_id, raw)
        return entry

    def callback_target(self, node_id: int) -> str:
        """Return the pre-registered dial-back destination; not caller authentication."""
        try:
            return self.callback_directory[node_id].callback_number
        except KeyError as exc:
            raise PermissionError("peer is not in the callback directory") from exc

    def authenticate_callback_session(self, node_id: int, challenge_response: Any, session_context: Any) -> int:
        if node_id not in self.callback_directory:
            raise PermissionError("peer is not in the callback directory")
        if self.callback_verifier is None:
            raise PermissionError("no callback challenge verifier is configured")
        if self.callback_verifier(node_id, challenge_response, session_context) is not True:
            raise PermissionError("callback challenge failed")
        return node_id

    def register_sep_mailbox(
        self, sep_digits: str, resource_name: str, *,
        password_verifier: Callable[[str | None, Any], bool] | None = None,
    ) -> None:
        if not isinstance(sep_digits, str) or not self._DIGITS.fullmatch(sep_digits):
            raise PSTNBridgeError("SEP must contain 1..20 decimal digits")
        self.sep_mailboxes[sep_digits] = (
            self.resources.canonicalize(resource_name), password_verifier
        )

    def resolve_sep(
        self, sep_digits: str, *, pwd: str | None = None, session_context: Any = None,
        now_s: int, policy: ResolvePolicy | None = None,
    ) -> ResolveResult:
        if not isinstance(sep_digits, str) or not self._DIGITS.fullmatch(sep_digits):
            return ResolveResult(ResolveStatus.INVALID_NAME, detail="invalid SEP address")
        entry = self.sep_mailboxes.get(sep_digits)
        if entry is None:
            return ResolveResult(ResolveStatus.NOT_FOUND, detail="SEP mailbox is not registered")
        name, verifier = entry
        if verifier is not None:
            if not isinstance(pwd, str) or verifier(pwd, session_context) is not True:
                return ResolveResult(ResolveStatus.UNAUTHORIZED, canonical_name=name,
                                     detail="SEP mailbox password verification failed")
        elif pwd is not None:
            return ResolveResult(ResolveStatus.UNAUTHORIZED, canonical_name=name,
                                 detail="PWD supplied but no password verifier is configured")
        return self.resources.resolve(name, now_s=now_s, policy=policy or ResolvePolicy())

    def register_dnis_action(self, dnis: str, *, page_id: int, button_id: int, sender_id: int) -> None:
        if not isinstance(dnis, str) or not self._DNIS.fullmatch(dnis):
            raise PSTNBridgeError("DNIS must contain 3..20 decimal digits")
        for name, value, maximum in (
            ("page_id", page_id, 255), ("button_id", button_id, 255), ("sender_id", sender_id, 0xFFFE)
        ):
            if isinstance(value, bool) or not isinstance(value, int) or not 1 <= value <= maximum:
                raise PSTNBridgeError(f"{name} is outside its valid range")
        self.dnis_actions[dnis] = DnisAction(dnis, page_id, button_id, sender_id)

    def dispatch_dnis(self, dnis: str, *, trunk_context: Any, now_ms: int):
        """Turn an authorized DID event into one ordinary 13-byte WEB_ACTION frame."""
        route = self.dnis_actions.get(dnis)
        if route is None:
            raise PermissionError("DNIS is not registered")
        if self.dnis_authorizer is None or self.dnis_authorizer(dnis, trunk_context) is not True:
            raise PermissionError("PSTN trunk is not authorized for this DNIS action")
        frame = codec.pack_web_action(route.page_id, route.button_id, route.sender_id)
        result = self.runtime.process_frame(frame, now_ms=now_ms)
        if not result.engine_result.accepted:
            raise PSTNBridgeError("RP13 rejected configured DNIS action: " + result.engine_result.reason)
        return result

    def process_authenticated_session(
        self, *, authenticated_node_id: int, frames: Iterable[bytes], now_ms: int,
        sep_digits: str | None = None, pwd: str | None = None, session_context: Any = None,
        now_s: int, resource_policy: ResolvePolicy | None = None,
    ) -> PSTNSessionResult:
        """Process frames only after a separate trusted authenticator admits the peer.

        authenticated_node_id MUST come from a challenge/protected-session verifier,
        never Caller ID, TSI, DTMF hints, SEP, NSF or the untrusted HELLO field.
        """
        peer = self.callback_directory.get(authenticated_node_id)
        if peer is None:
            raise PermissionError("authenticated peer is not provisioned")
        if isinstance(now_ms, bool) or not isinstance(now_ms, int) or now_ms < 0:
            raise PSTNBridgeError("now_ms must be a non-negative monotonic timestamp")
        if isinstance(now_s, bool) or not isinstance(now_s, int) or now_s < 0:
            raise PSTNBridgeError("now_s must be a non-negative epoch timestamp")
        incoming = list(frames)
        if not incoming:
            raise PSTNBridgeError("session contains no RP13 frames")

        self.rp13.state.expire(now_ms)
        if authenticated_node_id not in self.rp13.state.fax:
            self.rp13.install_fax_baseline(authenticated_node_id, peer.baseline)

        accepted = 0
        applied_rows: list[int] = []
        saw_hello = False
        for index, frame in enumerate(incoming):
            if not isinstance(frame, (bytes, bytearray, memoryview)) or len(frame) != codec.FRAME_SIZE:
                raise PSTNBridgeError(f"frame {index} is not exactly 13 bytes")
            raw = bytes(frame)
            decoded = codec.decode(raw, strict=False)
            if decoded is None:
                raise PSTNBridgeError(f"frame {index} is not a valid RP13 v1 frame")
            opcode = decoded["opcode"]
            explicit_id = decoded.get("node_id")
            if explicit_id is not None and explicit_id != authenticated_node_id:
                raise PermissionError("RP13 frame identity does not match authenticated session")
            if opcode == codec.OP_HELLO:
                if index != 0:
                    raise PSTNBridgeError("HELLO must be the first frame in a new PSTN session")
                saw_hello = True
            elif not saw_hello:
                raise PSTNBridgeError("RP13 session must begin with HELLO")
            if opcode == codec.OP_FAX_DELTA:
                row_y = decoded["row_y"]
                if row_y >= 60:
                    raise PSTNBridgeError("FAX_DELTA row_y must be in 0..59")
                if row_y in applied_rows:
                    raise PSTNBridgeError("duplicate FAX row in one reconstruction batch")
            result = self.runtime.process_frame(
                raw, now_ms=now_ms, peer_context={"node_id": authenticated_node_id}
            )
            if not result.engine_result.accepted:
                raise PSTNBridgeError(f"RP13 frame {index} rejected: {result.engine_result.reason}")
            accepted += 1
            if opcode == codec.OP_FAX_DELTA:
                applied_rows.append(row_y)

        framebuffer = self.rp13.state.fax.get(authenticated_node_id)
        if framebuffer is None:
            raise PSTNBridgeError("RP13 receiver has no installed FAX baseline")
        reconstructed_cid = self.resources.cid_for(bytes(framebuffer))
        receipt = {
            "schema": "lweb.pstn.fax-receipt.v1",
            "node_id": authenticated_node_id,
            "baseline_cid": peer.baseline_cid,
            "reconstructed_cid": reconstructed_cid,
            "applied_rows": len(applied_rows),
            "row_ids": sorted(applied_rows),
            "accepted_frames": accepted,
            "verification": "LOCAL_SHA256_CONTENT_ID_ONLY",
            "signature": None,
        }
        poll_response = None
        if sep_digits is not None:
            poll_response = self.resolve_sep(
                sep_digits, pwd=pwd, session_context=session_context,
                now_s=now_s, policy=resource_policy,
            )
        return PSTNSessionResult(
            authenticated_node_id, accepted, len(applied_rows), tuple(sorted(applied_rows)),
            peer.baseline_cid, reconstructed_cid, receipt, poll_response,
        )
