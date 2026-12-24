"""RP13 L-Web Identity Profile v1.0: Ed25519 credential and PoP encoding."""
from __future__ import annotations
import base64, hashlib, json, struct
from datetime import datetime, timezone
from typing import Any, Mapping
from nacl.exceptions import BadSignatureError
from nacl.signing import SigningKey, VerifyKey
from nacl.bindings import crypto_core_ed25519_is_valid_point

PROFILE_ID = "lweb-ed25519-v1"
CREDENTIAL_DOMAIN = b"RP13-LWEB-IDENTITY-CREDENTIAL-V1\x00"
PROOF_DOMAIN = b"RP13-LWEB-IDENTITY-POP-V1\x00"
MAX_TEXT_BYTES = 1024
MAX_CREDENTIAL_LIFETIME = 366 * 86400
MAX_PROOF_LIFETIME = 300


class ProfileFormatError(ValueError):
    pass


def _text(value: Any, field: str) -> bytes:
    if not isinstance(value, str) or not value:
        raise ProfileFormatError(f"{field} must be non-empty text")
    raw = value.encode("utf-8")
    if len(raw) > MAX_TEXT_BYTES:
        raise ProfileFormatError(f"{field} exceeds 1024 UTF-8 bytes")
    return struct.pack(">H", len(raw)) + raw


def _epoch(value: Any, field: str) -> int:
    if not isinstance(value, str) or not value:
        raise ProfileFormatError(f"{field} must be RFC 3339 text")
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        raise ProfileFormatError(f"{field} is not RFC 3339") from None
    if parsed.tzinfo is None or parsed.microsecond:
        raise ProfileFormatError(f"{field} requires timezone and whole seconds")
    result = int(parsed.astimezone(timezone.utc).timestamp())
    if result < 0 or result > 0xFFFFFFFFFFFFFFFF:
        raise ProfileFormatError(f"{field} outside supported range")
    return result


def _public_key(value: Any, field: str) -> bytes:
    if not isinstance(value, bytes) or len(value) != 32:
        raise ProfileFormatError(f"{field} must be a 32-byte Ed25519 public key")
    if not crypto_core_ed25519_is_valid_point(value):
        raise ProfileFormatError(f"{field} is not a valid Ed25519 point")
    return value


def _signature(value: Any, field: str) -> bytes:
    if not isinstance(value, str) or not value:
        raise ProfileFormatError(f"{field} must be unpadded base64url")
    try:
        raw = base64.urlsafe_b64decode(value + "=" * (-len(value) % 4))
    except (ValueError, TypeError):
        raise ProfileFormatError(f"{field} is invalid base64url") from None
    if len(raw) != 64 or base64.urlsafe_b64encode(raw).decode().rstrip("=") != value:
        raise ProfileFormatError(f"{field} must canonically encode 64 bytes")
    return raw


def _b64(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).decode("ascii").rstrip("=")


def canonical_credential(c: Mapping[str, Any]) -> bytes:
    if c.get("proofProfile") != PROFILE_ID:
        raise ProfileFormatError("unsupported credential profile")
    key = _public_key(c.get("subjectPublicKey"), "subjectPublicKey")
    start, end = _epoch(c.get("notBefore"), "notBefore"), _epoch(c.get("expiresAt"), "expiresAt")
    if end <= start or end - start > MAX_CREDENTIAL_LIFETIME:
        raise ProfileFormatError("credential validity exceeds 366 days or is invalid")
    return b"".join((CREDENTIAL_DOMAIN, b"\x01",
        _text(c.get("issuerPid"), "issuerPid"), _text(c.get("namespace"), "namespace"),
        _text(c.get("participantPid"), "participantPid"), _text(c.get("credentialId"), "credentialId"),
        key, struct.pack(">QQ", start, end), _text(PROFILE_ID, "proofProfile")))


def credential_reference(transcript: bytes, signature: bytes) -> str:
    return "lweb-cred-v1:" + hashlib.sha256(transcript + signature).hexdigest()


def canonical_proof(p: Mapping[str, Any]) -> bytes:
    if p.get("proofProfile") != PROFILE_ID:
        raise ProfileFormatError("unsupported proof profile")
    start, end = _epoch(p.get("issuedAt"), "issuedAt"), _epoch(p.get("expiresAt"), "expiresAt")
    if end <= start or end - start > MAX_PROOF_LIFETIME:
        raise ProfileFormatError("proof validity exceeds 300 seconds or is invalid")
    return b"".join((PROOF_DOMAIN, b"\x01",
        _text(p.get("challengeId"), "challengeId"), _text(p.get("participantPid"), "participantPid"),
        _text(p.get("credentialRef"), "credentialRef"), _text(p.get("audience"), "audience"),
        _text(p.get("purpose"), "purpose"), _text(p.get("nonce"), "nonce"),
        struct.pack(">QQ", start, end), _text(PROFILE_ID, "proofProfile")))


def issue_credential(*, issuer_seed: bytes, issuer_pid: str, namespace: str,
                     participant_pid: str, credential_id: str, subject_public_key: bytes,
                     not_before: str, expires_at: str) -> dict[str, Any]:
    if not isinstance(issuer_seed, bytes) or len(issuer_seed) != 32:
        raise ProfileFormatError("issuer seed must be exactly 32 bytes")
    credential: dict[str, Any] = {
        "issuerPid": issuer_pid, "namespace": namespace, "participantPid": participant_pid,
        "credentialId": credential_id, "subjectPublicKey": _public_key(subject_public_key, "subjectPublicKey"),
        "notBefore": not_before, "expiresAt": expires_at, "proofProfile": PROFILE_ID,
    }
    transcript = canonical_credential(credential)
    signature = SigningKey(issuer_seed).sign(transcript).signature
    credential["issuerSignature"] = _b64(signature)
    credential["credentialRef"] = credential_reference(transcript, signature)
    return credential


def create_proof(*, participant_seed: bytes, credential: Mapping[str, Any],
                 challenge: Mapping[str, Any]) -> dict[str, Any]:
    if not isinstance(participant_seed, bytes) or len(participant_seed) != 32:
        raise ProfileFormatError("participant seed must be exactly 32 bytes")
    if bytes(SigningKey(participant_seed).verify_key) != credential.get("subjectPublicKey"):
        raise ProfileFormatError("participant key does not match credential")
    proof: dict[str, Any] = {
        "challengeId": challenge.get("challengeId"), "participantPid": challenge.get("participantPid"),
        "credentialRef": credential.get("credentialRef"), "audience": challenge.get("audience"),
        "purpose": challenge.get("purpose"), "nonce": challenge.get("nonce"),
        "issuedAt": challenge.get("issuedAt"), "expiresAt": challenge.get("expiresAt"), "proofProfile": PROFILE_ID,
    }
    proof["participantSignature"] = _b64(SigningKey(participant_seed).sign(canonical_proof(proof)).signature)
    return proof


GRAPH_EVENT_DOMAIN = b"RP13-LWEB-GRAPH-EVENT-V1\x00"


def canonical_graph_event(event: Mapping[str, Any], proof: Mapping[str, Any]) -> bytes:
    """Canonical participant-signed event transcript, including its PoP proof."""
    topic = event.get("topic")
    if not isinstance(topic, Mapping):
        raise ProfileFormatError("Graph event topic is required")
    namespace, name = topic.get("namespace"), topic.get("name")
    if not isinstance(namespace, str) or not namespace or not isinstance(name, str) or not name:
        raise ProfileFormatError("Graph event topic fields are invalid")
    payload = event.get("payload")
    if isinstance(payload, bytes):
        encoded_payload = _b64(payload)
    elif isinstance(payload, str):
        try:
            decoded = base64.urlsafe_b64decode(payload + "=" * (-len(payload) % 4))
        except (ValueError, TypeError):
            raise ProfileFormatError("Graph event payload is invalid base64url") from None
        if _b64(decoded) != payload:
            raise ProfileFormatError("Graph event payload is not canonical base64url")
        encoded_payload = payload
    else:
        raise ProfileFormatError("Graph event payload is required")
    def canonical_time(value, field):
        if not isinstance(value, str) or not value:
            raise ProfileFormatError(f"Graph event {field} is required")
        try:
            parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
        except ValueError:
            raise ProfileFormatError(f"Graph event {field} is not RFC 3339") from None
        if parsed.tzinfo is None:
            raise ProfileFormatError(f"Graph event {field} requires a timezone")
        return parsed.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")

    expires_at = event.get("expiresAt")
    fields = {
        "topic": [namespace, name],
        "kind": event.get("kind"),
        "payload": encoded_payload,
        "contentType": event.get("contentType"),
        "createdAt": canonical_time(event.get("createdAt"), "createdAt"),
        "expiresAt": canonical_time(expires_at, "expiresAt") if expires_at is not None else None,
        "publisherPid": event.get("publisherPid"),
        "proof": dict(proof),
    }
    for key in ("kind", "contentType", "createdAt", "publisherPid"):
        if not isinstance(fields[key], str) or not fields[key]:
            raise ProfileFormatError(f"Graph event {key} is required")
    if fields["expiresAt"] is not None and not isinstance(fields["expiresAt"], str):
        raise ProfileFormatError("Graph event expiresAt must be text")
    try:
        body = json.dumps(fields, sort_keys=True, separators=(",", ":"),
                          ensure_ascii=False, allow_nan=False).encode("utf-8")
    except (TypeError, ValueError):
        raise ProfileFormatError("Graph event fields are not canonical JSON values") from None
    if len(body) > 1_450_000:
        raise ProfileFormatError("Graph event transcript exceeds the size limit")
    return GRAPH_EVENT_DOMAIN + b"\x01" + body


def sign_graph_event(*, participant_seed: bytes, event: Mapping[str, Any],
                     proof: Mapping[str, Any]) -> str:
    """Sign the complete Graph event and its PoP proof with the participant key."""
    if not isinstance(participant_seed, bytes) or len(participant_seed) != 32:
        raise ProfileFormatError("participant seed must be exactly 32 bytes")
    return _b64(SigningKey(participant_seed).sign(
        canonical_graph_event(event, proof)
    ).signature)


def verify_graph_event_signature(event: Mapping[str, Any], proof: Mapping[str, Any],
                                 credential: Mapping[str, Any]) -> bool:
    try:
        if not isinstance(event, Mapping) or not isinstance(proof, Mapping) or not isinstance(credential, Mapping):
            return False
        key = _public_key(credential.get("subjectPublicKey"), "subjectPublicKey")
        VerifyKey(key).verify(
            canonical_graph_event(event, proof),
            _signature(event.get("eventSignature"), "eventSignature"),
        )
        return True
    except (ProfileFormatError, BadSignatureError, TypeError, ValueError, AttributeError):
        return False


class Ed25519LWebIdentityProfileV1:
    profile_id = PROFILE_ID

    def verify_credential(self, credential: Mapping[str, Any], issuer_public_key: bytes) -> bool:
        try:
            key = _public_key(issuer_public_key, "issuer public key")
            transcript = canonical_credential(credential)
            signature = _signature(credential.get("issuerSignature"), "issuerSignature")
            if credential.get("credentialRef") != credential_reference(transcript, signature):
                return False
            VerifyKey(key).verify(transcript, signature)
            return True
        except (ProfileFormatError, BadSignatureError, TypeError, ValueError):
            return False

    def verify_proof(self, proof: Mapping[str, Any], credential: Mapping[str, Any]) -> bool:
        try:
            key = _public_key(credential.get("subjectPublicKey"), "subjectPublicKey")
            if proof.get("credentialRef") != credential.get("credentialRef"):
                return False
            if proof.get("participantPid") != credential.get("participantPid"):
                return False
            VerifyKey(key).verify(canonical_proof(proof),
                                  _signature(proof.get("participantSignature"), "participantSignature"))
            return True
        except (ProfileFormatError, BadSignatureError, TypeError, ValueError):
            return False
