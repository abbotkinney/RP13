"""Strict loader for owner-provisioned L-Web Graph identity trust material."""
from __future__ import annotations

import json
import stat
from pathlib import Path

from lweb_graph.identity import ChallengeStore, IssuerAuthority, PublisherProofVerifier
from lweb_graph.identity_profile_v1 import Ed25519LWebIdentityProfileV1, PROFILE_ID


class GraphIdentityConfigError(ValueError):
    """Identity host configuration is absent, unsafe, or incomplete."""


def _unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise GraphIdentityConfigError("duplicate JSON object key")
        result[key] = value
    return result


def _read_status_file(path: str):
    source = Path(path)
    if source.is_symlink() or not source.is_file():
        return None
    try:
        if stat.S_IMODE(source.stat().st_mode) & 0o022:
            return None
        value = json.loads(
            source.read_text(encoding="utf-8"), object_pairs_hook=_unique_object
        )
    except (OSError, UnicodeError, json.JSONDecodeError, GraphIdentityConfigError):
        return None
    if not isinstance(value, dict) or any(
        not isinstance(key, str) or status not in ("ACTIVE", "REVOKED")
        for key, status in value.items()
    ):
        return None
    return value


def load_graph_identity_verifier(path: str) -> PublisherProofVerifier:
    """Load public trust and registry snapshots; re-read revocation on every publish.

    The operator provisions the Network Owner public key and registry snapshots.
    No key, participant, credential, proof, or trust relationship is generated.
    """
    if not isinstance(path, str) or not path:
        raise GraphIdentityConfigError("identity config path is required")
    source = Path(path)
    if source.is_symlink() or not source.is_file():
        raise GraphIdentityConfigError("identity config must be a regular, non-symlink file")
    if stat.S_IMODE(source.stat().st_mode) & 0o022:
        raise GraphIdentityConfigError("identity config must not be group- or world-writable")
    try:
        data = json.loads(
            source.read_text(encoding="utf-8"), object_pairs_hook=_unique_object
        )
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        raise GraphIdentityConfigError("identity config is not readable strict UTF-8 JSON") from exc
    required = {"version", "audience", "authorities", "credentials", "proofs", "revocationFile"}
    if not isinstance(data, dict) or set(data) != required or data.get("version") != 1:
        raise GraphIdentityConfigError("identity config v1 has missing or unsupported fields")
    audience, revocation_path = data["audience"], data["revocationFile"]
    if not isinstance(audience, str) or not audience.strip():
        raise GraphIdentityConfigError("a non-empty Graph audience is required")
    if not isinstance(revocation_path, str) or not revocation_path:
        raise GraphIdentityConfigError("revocationFile must be a non-empty path")

    raw_authorities = data["authorities"]
    if not isinstance(raw_authorities, list) or not raw_authorities:
        raise GraphIdentityConfigError("owner-provisioned issuer authority is required")
    authorities = {}
    for item in raw_authorities:
        fields = {"issuerPid", "namespace", "publicKey", "proofProfiles", "parentIssuerPid"}
        required_fields = {"issuerPid", "namespace", "publicKey", "proofProfiles"}
        if not isinstance(item, dict) or set(item) - fields or not required_fields <= set(item):
            raise GraphIdentityConfigError("issuer authority has an invalid shape")
        try:
            public_key = bytes.fromhex(item["publicKey"])
        except (TypeError, ValueError):
            raise GraphIdentityConfigError("issuer publicKey must be hexadecimal") from None
        if len(public_key) != 32:
            raise GraphIdentityConfigError("issuer publicKey must encode 32 bytes")
        profiles = item["proofProfiles"]
        if profiles != [PROFILE_ID]:
            raise GraphIdentityConfigError("only lweb-ed25519-v1 is accepted by this host adapter")
        issuer_pid = item["issuerPid"]
        if not isinstance(issuer_pid, str) or not issuer_pid or issuer_pid in authorities:
            raise GraphIdentityConfigError("issuer PID is missing or duplicated")
        authorities[issuer_pid] = IssuerAuthority(
            issuer_pid=issuer_pid, namespace=item["namespace"],
            public_key=public_key, proof_profiles=frozenset(profiles),
            parent_issuer_pid=item.get("parentIssuerPid"),
        )

    raw_credentials, raw_proofs = data["credentials"], data["proofs"]
    if not isinstance(raw_credentials, dict) or not isinstance(raw_proofs, dict):
        raise GraphIdentityConfigError("credentials and proofs must be JSON objects")
    credentials = {}
    credential_fields = {
        "issuerPid", "namespace", "participantPid", "credentialId",
        "subjectPublicKey", "notBefore", "expiresAt", "proofProfile",
        "issuerSignature", "credentialRef", "status",
    }
    for reference, raw_credential in raw_credentials.items():
        if (not isinstance(reference, str) or not isinstance(raw_credential, dict) or
                set(raw_credential) != credential_fields):
            raise GraphIdentityConfigError("credential entries must use the complete v1 registry shape")
        if raw_credential.get("credentialRef") != reference:
            raise GraphIdentityConfigError("credential registry key does not match credentialRef")
        public_key_hex = raw_credential.get("subjectPublicKey")
        if (not isinstance(public_key_hex, str) or len(public_key_hex) != 64 or
                public_key_hex.lower() != public_key_hex):
            raise GraphIdentityConfigError("credential subjectPublicKey must be 32-byte lowercase hexadecimal")
        try:
            public_key = bytes.fromhex(public_key_hex)
        except ValueError:
            raise GraphIdentityConfigError("credential subjectPublicKey is invalid hexadecimal") from None
        credential = dict(raw_credential)
        credential["subjectPublicKey"] = public_key
        credentials[reference] = credential
    proof_fields = {
        "challengeId", "participantPid", "credentialRef", "audience",
        "purpose", "nonce", "issuedAt", "expiresAt", "proofProfile",
        "participantSignature",
    }
    proofs = {}
    for reference, proof in raw_proofs.items():
        if (not isinstance(reference, str) or not reference or
                not isinstance(proof, dict) or set(proof) != proof_fields):
            raise GraphIdentityConfigError("proof registry entries must use the complete v1 proof shape")
        if any(not isinstance(value, str) or not value for value in proof.values()):
            raise GraphIdentityConfigError("proof registry values must be non-empty strings")
        proofs[reference] = dict(proof)
    if _read_status_file(revocation_path) is None:
        raise GraphIdentityConfigError("revocation file is missing, unsafe, or invalid")

    def check_revocation(reference):
        current = _read_status_file(revocation_path)
        if current is None:
            return None
        status = current.get(reference)
        if status == "ACTIVE":
            return False
        if status == "REVOKED":
            return True
        return None

    return PublisherProofVerifier(
        authorities=authorities,
        profile_verifiers={PROFILE_ID: Ed25519LWebIdentityProfileV1()},
        credential_resolver=lambda reference: credentials.get(reference),
        proof_resolver=lambda reference: proofs.get(reference),
        revocation_checker=check_revocation,
        challenges=ChallengeStore(),
        audience=audience,
    )
