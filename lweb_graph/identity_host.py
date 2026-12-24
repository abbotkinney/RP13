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

    credentials, proofs = data["credentials"], data["proofs"]
    if not isinstance(credentials, dict) or not isinstance(proofs, dict):
        raise GraphIdentityConfigError("credentials and proofs must be JSON objects")
    if any(not isinstance(k, str) or not isinstance(v, dict) for k, v in credentials.items()):
        raise GraphIdentityConfigError("credential registry entries must be objects keyed by reference")
    if any(not isinstance(k, str) or not isinstance(v, dict) for k, v in proofs.items()):
        raise GraphIdentityConfigError("proof registry entries must be objects keyed by reference")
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
