"""Authenticated mTLS WebSocket ingress for L-Web Graph publisher admission.

The certificate fingerprint is only a transport principal. An owner-provisioned
fingerprint-to-PID map binds that principal to a PID; the existing Ed25519
credential and one-use proof-of-possession verifier remains authoritative.
"""
from __future__ import annotations

import asyncio
import base64
import hashlib
import json
import re
import secrets
import ssl
import stat
from pathlib import Path
from typing import Any, Mapping

from lweb_graph.identity import PublisherProofVerifier
from lweb_graph.identity_profile_v1 import verify_graph_event_signature

_FINGERPRINT = re.compile(r"^[0-9a-f]{64}$")
_MAX_MESSAGE = 1_500_000


def _unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate JSON key")
        result[key] = value
    return result


def load_client_certificate_map(path: str) -> dict[str, str]:
    """Load owner-approved SHA-256 DER-certificate fingerprints mapped to PIDs."""
    source = Path(path)
    if source.is_symlink() or not source.is_file():
        raise ValueError("client certificate map must be a regular non-symlink file")
    if stat.S_IMODE(source.stat().st_mode) & 0o022:
        raise ValueError("client certificate map must not be group- or world-writable")
    data = json.loads(source.read_text(encoding="utf-8"),
                      object_pairs_hook=_unique_object)
    if not isinstance(data, dict) or not data:
        raise ValueError("client certificate map must be a non-empty JSON object")
    result = {}
    for fingerprint, pid in data.items():
        if (not isinstance(fingerprint, str) or
                not _FINGERPRINT.fullmatch(fingerprint) or
                not isinstance(pid, str) or not pid.strip()):
            raise ValueError("client map entries must be lowercase SHA-256 hex to PID")
        result[fingerprint] = pid
    return result


def build_mtls_server_context(*, certificate: str, private_key: str,
                               client_ca: str) -> ssl.SSLContext:
    """Build a TLS server context that requires a client certificate."""
    for label, path in (("server certificate", certificate),
                        ("server private key", private_key),
                        ("client CA", client_ca)):
        source = Path(path)
        if source.is_symlink() or not source.is_file():
            raise ValueError(f"{label} must be a regular non-symlink file")
    key_mode = stat.S_IMODE(Path(private_key).stat().st_mode)
    if key_mode & 0o077:
        raise ValueError("TLS private key must not be accessible by group or others")
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.minimum_version = ssl.TLSVersion.TLSv1_2
    context.verify_mode = ssl.CERT_REQUIRED
    context.load_cert_chain(certificate, private_key)
    context.load_verify_locations(cafile=client_ca)
    return context


def _decode_payload(value: Any) -> bytes:
    if not isinstance(value, str) or not value or len(value) > 1_398_104:
        raise ValueError("payload must be non-empty base64url text within 1 MiB")
    try:
        raw = base64.urlsafe_b64decode(value + "=" * (-len(value) % 4))
    except (ValueError, TypeError):
        raise ValueError("payload is invalid base64url") from None
    if (not raw or len(raw) > 1_048_576 or
            base64.urlsafe_b64encode(raw).decode("ascii").rstrip("=") != value):
        raise ValueError("payload must canonically encode 1..1048576 bytes")
    return raw


def make_identity_ws_handler(runtime, verifier: PublisherProofVerifier,
                             certificate_map: Mapping[str, str]):
    """Create a connection-bound challenge and proof-verified publish handler."""
    base_resolver = verifier.proof_resolver
    live_proofs: dict[str, Mapping[str, Any]] = {}

    def resolve_proof(reference):
        if reference in live_proofs:
            return live_proofs[reference]
        return base_resolver(reference)

    # The live proof reference is server-generated, scoped to one in-flight
    # request, and never supplied by the remote participant.
    verifier.proof_resolver = resolve_proof

    async def handler(websocket):
        ssl_object = websocket.transport.get_extra_info("ssl_object")
        certificate_der = (ssl_object.getpeercert(binary_form=True)
                           if ssl_object is not None else None)
        if not certificate_der:
            await websocket.close(code=1008, reason="client certificate required")
            return
        fingerprint = hashlib.sha256(certificate_der).hexdigest()
        participant_pid = certificate_map.get(fingerprint)
        if participant_pid is None:
            await websocket.close(code=1008, reason="client certificate is not owner-authorized")
            return

        issued_on_connection: set[str] = set()
        await websocket.send(json.dumps({
            "type": "authenticated",
            "participantPid": participant_pid,
            "transport": "mutual-tls",
        }, separators=(",", ":")))
        try:
            async for message in websocket:
                if not isinstance(message, str) or len(message.encode("utf-8")) > _MAX_MESSAGE:
                    await websocket.send(json.dumps({"type": "error", "code": "invalid-message"}))
                    continue
                try:
                    request = json.loads(message, object_pairs_hook=_unique_object)
                    if not isinstance(request, dict):
                        raise ValueError("message must be a JSON object")
                    command = request.get("type")
                    if command == "challenge_request":
                        if set(request) != {"type"}:
                            raise ValueError("challenge request has unsupported fields")
                        if len(issued_on_connection) >= 16:
                            raise ValueError("connection challenge limit reached")
                        challenge = verifier.challenges.issue(
                            participant_pid=participant_pid,
                            audience=verifier.audience,
                            purpose=verifier.purpose,
                        )
                        issued_on_connection.add(challenge["challengeId"])
                        await websocket.send(json.dumps(
                            {"type": "challenge", "challenge": challenge},
                            separators=(",", ":"),
                        ))
                        continue

                    if command != "publish" or set(request) != {"type", "event", "proof"}:
                        raise ValueError("unsupported identity protocol message")
                    event = request["event"]
                    proof = request["proof"]
                    if not isinstance(event, dict) or not isinstance(proof, dict):
                        raise ValueError("event and proof must be JSON objects")
                    allowed_event_fields = {
                        "topic", "kind", "payload", "contentType", "createdAt",
                        "expiresAt", "publisherPid", "eventSignature",
                    }
                    required_event_fields = {
                        "topic", "kind", "payload", "contentType", "createdAt",
                        "publisherPid", "eventSignature",
                    }
                    if (set(event) - allowed_event_fields or
                            not required_event_fields <= set(event) or
                            event.get("publisherPid") != participant_pid):
                        raise ValueError("event shape or publisher PID is invalid for this authenticated participant")
                    challenge_id = proof.get("challengeId")
                    if not isinstance(challenge_id, str) or challenge_id not in issued_on_connection:
                        raise ValueError("proof challenge was not issued on this connection")
                    if proof.get("participantPid") != participant_pid:
                        raise ValueError("proof PID does not match authenticated certificate mapping")
                    credential_ref = proof.get("credentialRef")
                    if not isinstance(credential_ref, str) or not credential_ref:
                        raise ValueError("proof credential reference is required")
                    credential = verifier.credential_resolver(credential_ref)
                    signed_event = dict(event)
                    if not verify_graph_event_signature(signed_event, proof, credential):
                        raise ValueError("participant event signature is invalid or not bound to this event")
                    proof_ref = "live-proof:" + secrets.token_urlsafe(24)
                    live_proofs[proof_ref] = proof
                    admitted_event = dict(event)
                    admitted_event["payload"] = _decode_payload(event.get("payload"))
                    admitted_event["publisherPid"] = participant_pid
                    admitted_event["eventSignature"] = event["eventSignature"]
                    admitted_event["publisherProof"] = dict(proof)
                    admitted_event["proof"] = {
                        "participantPid": participant_pid,
                        "credentialRef": credential_ref,
                        "proofRef": proof_ref,
                        "proofProfile": proof.get("proofProfile"),
                    }
                    try:
                        receipt = await runtime.publish(
                            admitted_event, peer_id={"mtlsCertificateSha256": fingerprint}
                        )
                    finally:
                        live_proofs.pop(proof_ref, None)
                    issued_on_connection.discard(challenge_id)
                    await websocket.send(json.dumps(
                        {"type": "publish_result", "receipt": receipt},
                        separators=(",", ":"),
                    ))
                except Exception as exc:
                    await websocket.send(json.dumps({
                        "type": "rejected", "reason": str(exc)[:240]
                    }, separators=(",", ":")))
        finally:
            # Challenges remain one-use and expire in ChallengeStore; this
            # connection-local allow-list prevents their use from another session.
            issued_on_connection.clear()

    return handler
