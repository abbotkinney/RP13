"""Strict federation envelope validation for L-Web Graph GossipSub."""
from __future__ import annotations

import base64
import json
from collections.abc import Mapping
from typing import Any

from .identity import PublisherProofVerifier
from .identity_profile_v1 import Ed25519LWebIdentityProfileV1, verify_graph_event_signature


class FederatedEventError(ValueError):
    """A remote Graph event or its authenticated transport is invalid."""


def _unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise FederatedEventError("duplicate JSON key")
        result[key] = value
    return result


def peer_id_text(peer_id: Any) -> str | None:
    if peer_id is None:
        return None
    for method in ("to_string", "pretty"):
        render = getattr(peer_id, method, None)
        if callable(render):
            try:
                value = render()
                if isinstance(value, str) and value:
                    return value
            except Exception:
                pass
    value = str(peer_id)
    return value if value and value != "None" else None


def decode_graph_envelope(raw: bytes) -> tuple[dict[str, Any], dict[str, Any]]:
    if not isinstance(raw, bytes) or not raw or len(raw) > 1_500_000:
        raise FederatedEventError("Graph federation frame size is invalid")
    try:
        envelope = json.loads(raw.decode("utf-8"), object_pairs_hook=_unique_object)
    except (UnicodeError, json.JSONDecodeError) as exc:
        raise FederatedEventError("Graph federation frame is not strict UTF-8 JSON") from exc
    if not isinstance(envelope, dict) or set(envelope) != {"version", "event", "publisherProof"}:
        raise FederatedEventError("Graph federation envelope has an invalid shape")
    if envelope["version"] != 1:
        raise FederatedEventError("unsupported Graph federation envelope version")
    event, proof = envelope["event"], envelope["publisherProof"]
    if not isinstance(event, dict) or not isinstance(proof, dict):
        raise FederatedEventError("Graph event and publisher proof must be objects")
    if set(event) != {
        "topic", "kind", "payload", "contentType", "createdAt",
        "expiresAt", "publisherPid", "proof", "eventSignature",
    }:
        raise FederatedEventError("Graph event has missing or unsupported fields")
    payload = event.get("payload")
    if not isinstance(payload, str) or not payload:
        raise FederatedEventError("Graph payload must be canonical base64url")
    try:
        decoded = base64.urlsafe_b64decode(payload + "=" * (-len(payload) % 4))
    except (ValueError, TypeError):
        raise FederatedEventError("Graph payload is invalid base64url") from None
    if (not decoded or len(decoded) > 1_048_576 or
            base64.urlsafe_b64encode(decoded).decode("ascii").rstrip("=") != payload):
        raise FederatedEventError("Graph payload encoding or size is invalid")
    event = dict(event)
    event["payload"] = decoded
    event["publisherProof"] = proof
    if not isinstance(event.get("proof"), dict):
        raise FederatedEventError("Graph proof references are required")
    return event, proof


class FederatedGraphEventValidator:
    """Validate participant-signed events received from explicitly trusted nodes.

    The authenticated libp2p peer ID establishes the transport node, not the
    participant PID. Participant identity is independently established by the
    issuer-signed credential, Ed25519 proof, and event signature.
    """

    def __init__(self, verifier: PublisherProofVerifier, trusted_peer_ids=()):
        if not isinstance(verifier, PublisherProofVerifier):
            raise TypeError("a configured PublisherProofVerifier is required")
        self.verifier = verifier
        self.trusted_peer_ids = set(trusted_peer_ids)

    def validate_runtime_event(self, event, raw: bytes, peer_id: Any) -> bool:
        """Runtime callback shape: (normalized event, payload bytes, peer ID)."""
        if not isinstance(event, Mapping) or not isinstance(event.get("topic"), Mapping):
            return False
        return self(event["topic"], raw, peer_id)

    def __call__(self, topic_ref, raw: bytes, peer_id: Any) -> bool:
        try:
            if peer_id is None:
                # Locally-originated publication has already passed the mTLS
                # challenge store; this branch checks the signed wire envelope.
                pass
            elif peer_id_text(peer_id) not in self.trusted_peer_ids:
                return False
            event, proof = decode_graph_envelope(raw)
            topic = event.get("topic")
            if topic != topic_ref:
                return False
            references = event.get("proof")
            if not isinstance(references, Mapping):
                return False
            if references.get("participantPid") != event.get("publisherPid"):
                return False
            if references.get("credentialRef") != proof.get("credentialRef"):
                return False
            self.verifier.verify(event, proof_override=proof, consume_challenge=False)
            credential = self.verifier.credential_resolver(references["credentialRef"])
            adapter = self.verifier.profile_verifiers.get(references.get("proofProfile"))
            if not isinstance(adapter, Ed25519LWebIdentityProfileV1):
                return False
            if not verify_graph_event_signature(event, proof, credential):
                return False
            return True
        except Exception:
            return False

