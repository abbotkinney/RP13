"""Adapter for Phonecian's existing Ed25519 resource-manifest signature profile.

The LWeb Resource Engine intentionally leaves its manifest serialization to a
caller-supplied verifier. This adapter binds RID, CID, size, revision and a
local-object-store locator using PHONECIAN-OSCAR-RESOURCE-MANIFEST-V1. It does
not claim that LWeb-only display metadata is covered by that signature.
"""
from __future__ import annotations

import hashlib
from typing import Any

from nacl.bindings import crypto_core_ed25519_is_valid_point
from nacl.exceptions import BadSignatureError
from nacl.signing import SigningKey, VerifyKey


DOMAIN = b"PHONECIAN-OSCAR-RESOURCE-MANIFEST-V1"
MAX_LEASE_TICKS = 86_400


def node_key_from_public_key(public_key: bytes) -> bytes:
    if not isinstance(public_key, bytes) or len(public_key) != 32:
        raise ValueError("Ed25519 public key must be 32 bytes")
    return hashlib.sha256(public_key).digest()[:16]


def _lease_ticks(manifest: Any) -> int:
    if manifest.expires_at is None:
        return MAX_LEASE_TICKS
    lease = int(manifest.expires_at) - int(manifest.issued_at)
    if not 1 <= lease <= MAX_LEASE_TICKS:
        raise ValueError("resource lease is outside Phonecian manifest bounds")
    return lease


def canonical_resource_manifest(
    *,
    public_key: bytes,
    rid: str,
    cid: str,
    size: int,
    revision: int,
    lease_ticks: int,
) -> bytes:
    if len(public_key) != 32 or not crypto_core_ed25519_is_valid_point(public_key):
        raise ValueError("weak or invalid Ed25519 public key")
    object_id = bytes.fromhex(rid)
    content_digest = bytes.fromhex(cid)
    if len(object_id) != 32 or len(content_digest) != 32:
        raise ValueError("RID and CID must be SHA-256 digests")
    if not 1 <= size <= 0xFFFFFFFFFFFFFFFF:
        raise ValueError("resource size must be a positive u64")
    if not 1 <= revision <= 0xFFFFFFFFFFFFFFFF:
        raise ValueError("resource revision must be a positive u64")
    if not 1 <= lease_ticks <= MAX_LEASE_TICKS:
        raise ValueError("lease_ticks outside Phonecian manifest bounds")
    subject = node_key_from_public_key(public_key)
    # Phonecian ResourceManifest: Public visibility, one LocalObjectStore
    # locator whose opaque locator_id is the content digest.
    return b"".join((
        DOMAIN,
        subject,
        object_id,
        b"\x01",
        content_digest,
        size.to_bytes(8, "little"),
        revision.to_bytes(8, "little"),
        lease_ticks.to_bytes(4, "little"),
        b"\x01",
        content_digest,
        b"\x01",  # StorageProvider::LocalObjectStore
        b"\x00",  # PointClass::Public
        lease_ticks.to_bytes(4, "little"),
        b"\x00",  # preference
    ))


class PhonecianResourceSigner:
    def __init__(self, seed: bytes):
        if not isinstance(seed, bytes) or len(seed) != 32:
            raise ValueError("resource signing seed must be exactly 32 bytes")
        self._key = SigningKey(seed)
        self.public_key = bytes(self._key.verify_key)
        if not crypto_core_ed25519_is_valid_point(self.public_key):
            raise ValueError("generated Ed25519 public key is invalid")
        self.subject = node_key_from_public_key(self.public_key)
        self.publisher = "phonecian:" + self.subject.hex()

    def sign_manifest(self, manifest: Any) -> bytes:
        lease = _lease_ticks(manifest)
        transcript = canonical_resource_manifest(
            public_key=self.public_key,
            rid=manifest.rid,
            cid=manifest.cid,
            size=manifest.size,
            revision=manifest.revision,
            lease_ticks=lease,
        )
        signature = self._key.sign(transcript).signature
        return self.public_key + signature

    @staticmethod
    def verify_manifest(manifest: Any) -> bool:
        signature = manifest.signature
        if not isinstance(signature, bytes) or len(signature) != 96:
            return False
        public_key, signature_bytes = signature[:32], signature[32:]
        if not crypto_core_ed25519_is_valid_point(public_key):
            return False
        if manifest.publisher != "phonecian:" + node_key_from_public_key(public_key).hex():
            return False
        # This first vertical slice signs immutable object identity, content,
        # size, revision and the local-object-store lease. It does not accept
        # LWeb-only dependency/schema metadata as signed claims.
        if manifest.dependencies or manifest.schema_id is not None or manifest.schema_version is not None:
            return False
        try:
            transcript = canonical_resource_manifest(
                public_key=public_key,
                rid=manifest.rid,
                cid=manifest.cid,
                size=manifest.size,
                revision=manifest.revision,
                lease_ticks=_lease_ticks(manifest),
            )
            VerifyKey(public_key).verify(transcript, signature_bytes)
            return True
        except (ValueError, BadSignatureError, TypeError):
            return False
