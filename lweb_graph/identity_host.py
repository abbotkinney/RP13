"""Strict loader for owner-provisioned L-Web Graph identity trust material.

The JSON file contains public trust data only. Private signing keys must remain
in external owner-controlled secret storage. Missing or unknown revocation
state is never interpreted as active.
"""
from __future__ import annotations

import json
import os
import stat
from pathlib import Path
from typing import Any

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


def load_graph_identity_verifier(path: str) -> PublisherProofVerifier:
    """Load an explicit owner trust bundle and construct a fail-closed verifier.

    Required top-level fields: version, audience, authorities, credentials,
    proofs, and revocation. Credential/proof values are authoritative registry
    snapshots provisioned by the operator; this loader does not issue them.
    """
    if not isinstance(path, str) or not path:
        raise GraphIdentityConfigError("identity config path is required")
    source = Path(path)
    if source.is_symlink() or not source.is_file():
        raise GraphIdentityConfigError("identity config must be a regular, non-symlink file")
    mode = stat.S_IMODE(source.stat().st_mode)
    if mode & 0o022:
        raise GraphIdentityConfigError("identity config must not be group- or world-writable")
    try:
        data = json.loads(source.read_text(encoding="utf-8"), object_pairs_hook=_unique_object)
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        raise GraphIdentityConfigError("identity config could not be read as strict UTF-8 JSON") from exc
    if not isinstance(data, dict) or data.get("version") != 1:
        raise GraphIdentityConfigError("identity config version 1 is required")
    required = {"version", "audience", "authorities", "credentials", "proofs", "revocationFile"}
    if set(data) != required:
        raise GraphIdentityConfigError("identity config has missing or unsupported top-level fields")
    audience = data["audience"]
    if not isinstance(audience, str) or not audience.strip():
        raise GraphIdentityConfigError("a non-empty Graph audience is required")

    raw_authorities = data["authorities"]
    if not isinstance(raw_authorities, list) or not raw_authorities:
        raise GraphIdentityConfigError("at least one owner-provisioned issuer authority is required")
    authorities = {}
    for item in raw_authorities:
        if not isinstance(item, dict) or set(item) - {
            "issuerPid", "namespace", "publicKey", "proofProfiles", "parentIssuerPid"
        } or not {"issuerPid", "namespace", "publicKey", "proofProfiles"} <= set(item):
            raise GraphIdentityConfigError("issuer authority has an invalid shape")
        try:
            public_key = bytes.fromhex(item["publicKey"])
        except (TypeError, ValueError):
            raise GraphIdentityConfigError("issuer publicKey must be hexadecimal") from None
        profiles = item["proofProfiles"]
        if profiles != [PROFILE_ID]:
            raise GraphIdentityConfigError("only the explicitly implemented lweb-ed25519-v1 profile is accepted")
        authority = IssuerAuthority(
            issuer_pid=item["issuerPid"], namespace=item["namespace"],
            public_key=public_key, proof_profiles=frozenset(profiles),
            parent_issuer_pid=item.get("parentIssuerPid"),
        )
        if authority.issuer_pid in authorities:
            raise GraphIdentityConfigError("duplicate issuer PID")
        authorities[authority.issuer_pid] = authority

    credentials, proofs, revocation = data["credentials"], data["proofs"], data["revocation"]
    if not all(isinstance(value, dict) for value in (credentials, proofs, revocation)):
        raise GraphIdentityConfigError("credentials, proofs, and revocation must be JSON objects")
    if any(not isinstance(k, str) or not isinstance(v, dict) for k, v in credentials.items()):
        raise GraphIdentityConfigError("credential registry entries must be objects keyed by credential reference")
    if any(not isinstance(k, str) or not isinstance(v, dict) for k, v in proofs.items()):
        raise GraphIdentityConfigError("proof registry entries must be objects keyed by proof reference")
    if any(not isinstance(k, str) or v not in ("ACTIVE", "REVOKED") for k, v in revocation.items()):
        raise GraphIdentityConfigError("revocation entries must be ACTIVE or REVOKED")

    def resolve(registry):
        return lambda reference: registry.get(reference)

    def check_revocation(reference):
        status = revocation.get(reference)
        if status == "ACTIVE":
            return False
        if status == "REVOKED":
            return True
        return None

    return PublisherProofVerifier(
        authorities=authorities,
        profile_verifiers={PROFILE_ID: Ed25519LWebIdentityProfileV1()},
        credential_resolver=resolve(credentials),
        proof_resolver=resolve(proofs),
        revocation_checker=check_revocation,
        challenges=ChallengeStore(),
        audience=audience,
    )
