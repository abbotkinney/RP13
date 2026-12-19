"""Optional LXMF carrier for signed RPJ envelopes.

LXMF supplies encrypted, signed, routed and optionally store-and-forward
message delivery. RPJ still validates the carried envelope and RP-13 remains
the canonical frame. The adapter does not reinterpret LXMF identity hashes as
RP-13 node IDs.
"""
from __future__ import annotations

import json
import time
from dataclasses import dataclass
from typing import Any, Callable, Mapping

import rp13_rpj
from rp13_state_engine import StateEngine


TITLE = "LWeb RPJ/1"
PREFIX = "LWEB-RPJ/1\n"
MAX_CONTENT_CHARS = rp13_rpj.MAX_BODY_BYTES + len(PREFIX)


class LXMFAdapterError(ValueError):
    pass


@dataclass(frozen=True)
class LXMFReceipt:
    source_hash: bytes
    node_id: int
    envelope_id: str
    results: tuple[dict, ...]
    duplicate: bool = False


class LWebLXMFAdapter:
    """Move RPJ envelopes through a caller-owned LXMF LXMRouter.

    trusted_sources maps 16-byte LXMF delivery destination hashes to RP-13
    node IDs. keyring maps those node IDs to the RPJ HMAC verification keys.
    Reticulum identities, LXMF destination hashes and RP-13 node IDs remain
    separate namespaces.
    """

    def __init__(
        self, router: Any, source: Any, engine: StateEngine, *,
        local_node_id: int,
        trusted_sources: Mapping[bytes, int],
        keyring: Mapping[int, bytes],
        lxmf: Any = None,
        clock: Callable[[], float] = time.time,
        on_receipt: Callable[[LXMFReceipt], None] | None = None,
    ):
        if router is None or source is None or engine is None:
            raise TypeError("router, source destination and StateEngine are required")
        if isinstance(local_node_id, bool) or not isinstance(local_node_id, int) or not 1 <= local_node_id <= 0xFFFE:
            raise ValueError("local_node_id must be a non-reserved RP-13 ID")
        self.router = router
        self.source = source
        self.engine = engine
        self.local_node_id = local_node_id
        self.lxmf = lxmf or self._import_lxmf()
        self.clock = clock
        self.on_receipt = on_receipt
        self.trusted_sources: dict[bytes, int] = {}
        for source_hash, node_id in trusted_sources.items():
            if not isinstance(source_hash, bytes) or len(source_hash) != 16:
                raise ValueError("trusted LXMF source hashes must be 16 bytes")
            if isinstance(node_id, bool) or not isinstance(node_id, int) or not 1 <= node_id <= 0xFFFE:
                raise ValueError("trusted source node IDs must be non-reserved RP-13 IDs")
            self.trusted_sources[bytes(source_hash)] = node_id
        self.keyring = dict(keyring)
        for node_id in set(self.trusted_sources.values()) | {self.local_node_id}:
            key = self.keyring.get(node_id)
            if not isinstance(key, bytes) or len(key) < 32:
                raise ValueError(f"missing RPJ HMAC key for node {node_id}")
        self.cache = rp13_rpj.IdempotencyCache()
        self.receipts: list[LXMFReceipt] = []
        self.errors: list[str] = []
        self.router.register_delivery_callback(self.handle_delivery)

    @staticmethod
    def _import_lxmf():
        try:
            import LXMF  # type: ignore
        except ImportError as exc:
            raise RuntimeError("LXMF is optional; install the lxmf package to enable this carrier") from exc
        return LXMF

    def send_frames(
        self, destination: Any, *, node_id: int, frames: list[bytes],
        key: bytes, expires_at: int | None = None,
        correlation_id: str | None = None, desired_method: int | None = None,
    ) -> Any:
        """Sign a normal RPJ envelope and dispatch it through the LXMRouter."""
        envelope = rp13_rpj.sign_envelope(
            timestamp=int(self.clock()), node_id=node_id, frames=frames,
            key=key, expires_at=expires_at, correlation_id=correlation_id,
        )
        return self.send_envelope(destination, envelope, desired_method=desired_method)

    def send_envelope(self, destination: Any, envelope: dict, *, desired_method: int | None = None) -> Any:
        destination_hash = getattr(destination, "hash", None)
        if destination_hash not in self.trusted_sources:
            raise LXMFAdapterError("outbound LXMF destination is not in the trusted-source registry")
        checked = rp13_rpj.validate_envelope(
            envelope, now_s=int(self.clock()), keyring=self.keyring,
            require_signature=True,
        )
        if checked.node_id != self.local_node_id:
            raise LXMFAdapterError("outbound RPJ node ID does not match this LXMF source identity")
        encoded = json.dumps(envelope, separators=(",", ":"), sort_keys=True)
        if len(encoded.encode("utf-8")) > rp13_rpj.MAX_BODY_BYTES:
            raise LXMFAdapterError("RPJ envelope exceeds the RPJ JSON body limit")
        body = PREFIX + encoded
        if len(body) > MAX_CONTENT_CHARS:
            raise LXMFAdapterError("RPJ envelope exceeds the LXMF carrier content limit")
        kwargs = {}
        if desired_method is not None:
            kwargs["desired_method"] = desired_method
        message = self.lxmf.LXMessage(destination, self.source, body, TITLE, **kwargs)
        self.router.handle_outbound(message)
        return message

    def handle_delivery(self, message: Any) -> LXMFReceipt | None:
        """Admit only signed LXMF deliveries from a pinned source and RPJ node."""
        try:
            if getattr(message, "signature_validated", False) is not True:
                raise LXMFAdapterError("LXMF source signature is not validated")
            source_hash = getattr(message, "source_hash", None)
            expected_node = self.trusted_sources.get(source_hash)
            if expected_node is None:
                raise LXMFAdapterError("LXMF source is not in the trusted-source registry")
            if getattr(message, "destination_hash", None) != getattr(self.source, "hash", None):
                raise LXMFAdapterError("LXMF message is addressed to a different LWeb destination")
            title = message.title_as_string() if callable(getattr(message, "title_as_string", None)) else getattr(message, "title", None)
            if title != TITLE:
                raise LXMFAdapterError("message is not an LWeb RPJ carrier")
            content = message.content_as_string() if callable(getattr(message, "content_as_string", None)) else getattr(message, "content", None)
            if not isinstance(content, str) or not content.startswith(PREFIX) or len(content) > MAX_CONTENT_CHARS:
                raise LXMFAdapterError("missing or oversized RPJ carrier payload")
            envelope = json.loads(content[len(PREFIX):])
            validated = rp13_rpj.validate_envelope(
                envelope, now_s=int(self.clock()), keyring=self.keyring,
                require_signature=True,
            )
            if validated.node_id != expected_node:
                raise LXMFAdapterError("LXMF source-to-RP-13 node binding mismatch")
            if self.cache.seen_or_add(validated.envelope_id):
                receipt = LXMFReceipt(source_hash, expected_node, validated.envelope_id, (), True)
            else:
                results = tuple(rp13_rpj.apply_envelope(validated, self.engine))
                receipt = LXMFReceipt(source_hash, expected_node, validated.envelope_id, results)
            self.receipts.append(receipt)
            if self.on_receipt is not None:
                self.on_receipt(receipt)
            return receipt
        except Exception as exc:
            self.errors.append(str(exc))
            return None
