"""Profile-neutral L-Web publisher identity verification.

This module enforces issuer authority, credential lifecycle, challenge freshness,
proof-of-possession, audience binding, and revocation. Cryptographic encoding and
signature algorithms remain profile-owned: no default or guessed profile is
provided. A deployment must explicitly configure a verifier for every accepted
profile and owner-controlled trust anchors.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
import secrets
import threading
from typing import Any, Callable, Mapping, Protocol


class IdentityVerificationError(ValueError):
    """Raised when publisher identity or proof cannot be established."""


def _time(value: Any, field: str) -> datetime:
    if not isinstance(value, str) or not value:
        raise IdentityVerificationError(f"{field} is required")
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        raise IdentityVerificationError(f"{field} is not RFC 3339") from None
    if parsed.tzinfo is None:
        raise IdentityVerificationError(f"{field} must include a timezone")
    return parsed.astimezone(timezone.utc)


@dataclass(frozen=True)
class IssuerAuthority:
    issuer_pid: str
    namespace: str
    public_key: bytes
    proof_profiles: frozenset[str]
    parent_issuer_pid: str | None = None
    active: bool = True


class IdentityProfileVerifier(Protocol):
    """A versioned profile adapter owns parsing, canonical bytes, and crypto."""

    def verify_credential(self, credential: Mapping[str, Any],
                          issuer_public_key: bytes) -> bool: ...

    def verify_proof(self, proof: Mapping[str, Any],
                     credential: Mapping[str, Any]) -> bool: ...


class ChallengeStore:
    """One-use, audience- and purpose-bound proof-of-possession challenges."""

    def __init__(self, *, ttl_seconds: int = 120, max_entries: int = 100_000):
        if not 1 <= ttl_seconds <= 600 or max_entries < 1:
            raise ValueError("invalid challenge-store bounds")
        self.ttl = timedelta(seconds=ttl_seconds)
        self.max_entries = max_entries
        self._lock = threading.Lock()
        self._pending: dict[str, dict[str, Any]] = {}

    def issue(self, *, participant_pid: str, audience: str, purpose: str,
              now: datetime | None = None) -> dict[str, str]:
        if not all(isinstance(x, str) and x for x in
                   (participant_pid, audience, purpose)):
            raise ValueError("participant, audience, and purpose are required")
        instant = (now or datetime.now(timezone.utc)).astimezone(timezone.utc).replace(microsecond=0)
        challenge_id = secrets.token_urlsafe(24)
        nonce = secrets.token_urlsafe(32)
        expires = instant + self.ttl
        record = {
            "participantPid": participant_pid, "audience": audience,
            "purpose": purpose, "nonce": nonce, "issuedAt": instant.isoformat(),
            "expiresAt": expires.isoformat(),
        }
        with self._lock:
            self._purge(instant)
            if len(self._pending) >= self.max_entries:
                raise IdentityVerificationError("challenge capacity exhausted")
            self._pending[challenge_id] = record
        return {"challengeId": challenge_id, **record}

    def consume(self, proof: Mapping[str, Any], *, now: datetime) -> None:
        challenge_id = proof.get("challengeId")
        if not isinstance(challenge_id, str) or not challenge_id:
            raise IdentityVerificationError("proof challenge reference is required")
        with self._lock:
            expected = self._pending.get(challenge_id)
            if expected is None:
                raise IdentityVerificationError("unknown, expired, or replayed challenge")
            for field in ("participantPid", "audience", "purpose", "nonce",
                          "issuedAt", "expiresAt"):
                if proof.get(field) != expected[field]:
                    raise IdentityVerificationError("proof does not match its challenge")
            if now >= _time(expected["expiresAt"], "challenge expiry"):
                self._pending.pop(challenge_id, None)
                raise IdentityVerificationError("challenge expired")
            # Consume only after the profile adapter has verified the proof signature.
            self._pending.pop(challenge_id, None)

    def _purge(self, now: datetime) -> None:
        expired = [key for key, item in self._pending.items()
                   if now >= _time(item["expiresAt"], "challenge expiry")]
        for key in expired:
            self._pending.pop(key, None)


class PublisherProofVerifier:
    """Concrete fail-closed publisher admission policy.

    Credential/proof documents are resolved by opaque references. Their profile
    adapter verifies signatures and signed-field integrity. This verifier checks
    owner-configured issuer authority, PID binding, lifecycle, audience, freshness,
    single-use challenges, and revocation.
    """

    def __init__(
        self,
        *,
        authorities: Mapping[str, IssuerAuthority],
        profile_verifiers: Mapping[str, IdentityProfileVerifier],
        credential_resolver: Callable[[str], Mapping[str, Any] | None],
        proof_resolver: Callable[[str], Mapping[str, Any] | None],
        revocation_checker: Callable[[str], bool],
        challenges: ChallengeStore,
        audience: str,
        purpose: str = "lweb.graph.publish",
        clock: Callable[[], datetime] = lambda: datetime.now(timezone.utc),
    ):
        self.authorities = dict(authorities)
        self.profile_verifiers = dict(profile_verifiers)
        self.credential_resolver = credential_resolver
        self.proof_resolver = proof_resolver
        self.revocation_checker = revocation_checker
        self.challenges = challenges
        self.audience = audience
        self.purpose = purpose
        self.clock = clock
        if not self.authorities or not self.profile_verifiers or not audience:
            raise ValueError("explicit authorities, profiles, and audience are required")
        if any(key != value.issuer_pid or not value.active
               for key, value in self.authorities.items()):
            raise ValueError("authority map contains an invalid or inactive issuer")
        roots = [a for a in self.authorities.values() if a.parent_issuer_pid is None]
        if len(roots) != 1:
            raise ValueError("exactly one configured Network Owner root issuer is required")
        for authority in self.authorities.values():
            if authority.parent_issuer_pid is not None:
                if authority.parent_issuer_pid not in self.authorities:
                    raise ValueError("delegated issuer has no configured parent")
                if authority.parent_issuer_pid == authority.issuer_pid:
                    raise ValueError("issuer delegation cycle")
        for issuer_pid in self.authorities:
            visited: set[str] = set()
            current = issuer_pid
            while self.authorities[current].parent_issuer_pid is not None:
                if current in visited:
                    raise ValueError("issuer delegation cycle")
                visited.add(current)
                current = self.authorities[current].parent_issuer_pid
            if current != roots[0].issuer_pid:
                raise ValueError("issuer is outside the Network Owner trust hierarchy")

    def __call__(self, event: dict[str, Any], payload: bytes,
                 peer_id: Any = None) -> bool:
        try:
            self.verify(event)
            return True
        except Exception:
            return False

    def verify(self, event: Mapping[str, Any], *,\n               proof_override: Mapping[str, Any] | None = None,\n               consume_challenge: bool = True) -> None:
        publisher_pid = event.get("publisherPid")
        proof_refs = event.get("proof")
        if not isinstance(publisher_pid, str) or not isinstance(proof_refs, Mapping):
            raise IdentityVerificationError("publisher PID and proof references are required")
        credential_ref = proof_refs.get("credentialRef")
        proof_ref = proof_refs.get("proofRef")
        profile = proof_refs.get("proofProfile")
        if not all(isinstance(x, str) and x for x in
                   (credential_ref, proof_ref, profile)):
            raise IdentityVerificationError("credential, proof, and profile references are required")
        credential = self.credential_resolver(credential_ref)
        proof = proof_override if proof_override is not None else self.proof_resolver(proof_ref)
        if not isinstance(credential, Mapping) or not isinstance(proof, Mapping):
            raise IdentityVerificationError("credential or proof reference did not resolve")
        issuer_pid = credential.get("issuerPid")
        authority = self.authorities.get(issuer_pid)
        if authority is None or not authority.active:
            raise IdentityVerificationError("credential issuer is not trusted")
        if credential.get("namespace") != authority.namespace:
            raise IdentityVerificationError("credential is outside issuer namespace")
        if credential.get("participantPid") != publisher_pid:
            raise IdentityVerificationError("publisher PID does not match credential")
        if proof_refs.get("participantPid") != publisher_pid:
            raise IdentityVerificationError("proof reference PID does not match publisher")
        if credential.get("credentialRef") != credential_ref:
            raise IdentityVerificationError("credential reference mismatch")
        if credential.get("proofProfile") != profile or profile not in authority.proof_profiles:
            raise IdentityVerificationError("credential proof profile is not authorized")
        adapter = self.profile_verifiers.get(profile)
        if adapter is None:
            raise IdentityVerificationError("no verifier is configured for proof profile")
        now = self.clock().astimezone(timezone.utc)
        if credential.get("status") != "ACTIVE":
            raise IdentityVerificationError("credential is not active")
        if now < _time(credential.get("notBefore"), "credential notBefore"):
            raise IdentityVerificationError("credential is not yet valid")
        if now >= _time(credential.get("expiresAt"), "credential expiry"):
            raise IdentityVerificationError("credential expired")
        if not adapter.verify_credential(credential, authority.public_key):
            raise IdentityVerificationError("credential signature is invalid")
        if self.revocation_checker(credential_ref) is not False:
            raise IdentityVerificationError("credential revocation status is not clear")
        if proof.get("participantPid") != publisher_pid:
            raise IdentityVerificationError("proof PID mismatch")
        if proof.get("credentialRef") != credential_ref:
            raise IdentityVerificationError("proof credential mismatch")
        if proof.get("proofProfile") != profile:
            raise IdentityVerificationError("proof profile mismatch")
        if proof.get("audience") != self.audience or proof.get("purpose") != self.purpose:
            raise IdentityVerificationError("proof audience or purpose mismatch")
        issued = _time(proof.get("issuedAt"), "proof issuedAt")
        expires = _time(proof.get("expiresAt"), "proof expiresAt")
        if issued > now or expires <= now or expires <= issued:
            raise IdentityVerificationError("proof is outside its validity window")
        if not adapter.verify_proof(proof, credential):
            raise IdentityVerificationError("proof-of-possession signature is invalid")
        if consume_challenge:\n            self.challenges.consume(proof, now=now)
