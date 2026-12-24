import unittest
from datetime import datetime, timedelta, timezone

from lweb_graph.identity import (
    ChallengeStore, IdentityVerificationError, IssuerAuthority,
    PublisherProofVerifier,
)


class TestProfileAdapter:
    """Deterministic adapter fixture; production must supply an approved crypto profile."""

    def verify_credential(self, credential, issuer_public_key):
        return credential.get("credentialSignatureValid") is True

    def verify_proof(self, proof, credential):
        return proof.get("proofSignatureValid") is True


class PublisherProofVerifierTests(unittest.TestCase):
    def setUp(self):
        self.now = datetime(2026, 12, 24, 12, 0, tzinfo=timezone.utc)
        self.challenges = ChallengeStore()
        self.challenge = self.challenges.issue(
            participant_pid="pid:alice", audience="graph-node-1",
            purpose="lweb.graph.publish", now=self.now,
        )
        self.credential = {
            "credentialRef": "cred:alice", "participantPid": "pid:alice",
            "issuerPid": "pid:root", "namespace": "participants",
            "proofProfile": "profile:owner-approved", "status": "ACTIVE",
            "notBefore": (self.now - timedelta(minutes=1)).isoformat(),
            "expiresAt": (self.now + timedelta(hours=1)).isoformat(),
            "credentialSignatureValid": True,
        }
        self.proof = {
            **self.challenge,
            "participantPid": "pid:alice", "credentialRef": "cred:alice",
            "proofProfile": "profile:owner-approved",
            "proofSignatureValid": True,
        }
        self.event = {
            "publisherPid": "pid:alice",
            "proof": {
                "participantPid": "pid:alice", "credentialRef": "cred:alice",
                "proofRef": "proof:alice", "proofProfile": "profile:owner-approved",
            },
        }
        self.verifier = PublisherProofVerifier(
            authorities={
                "pid:root": IssuerAuthority(
                    issuer_pid="pid:root", namespace="participants",
                    public_key=b"owner-configured-public-key",
                    proof_profiles=frozenset({"profile:owner-approved"}),
                )
            },
            profile_verifiers={"profile:owner-approved": TestProfileAdapter()},
            credential_resolver=lambda ref: self.credential if ref == "cred:alice" else None,
            proof_resolver=lambda ref: self.proof if ref == "proof:alice" else None,
            revocation_checker=lambda ref: False,
            challenges=self.challenges, audience="graph-node-1",
            clock=lambda: self.now,
        )

    def test_valid_enrolled_publisher_is_admitted(self):
        self.verifier.verify(self.event)

    def test_challenge_replay_is_rejected(self):
        self.verifier.verify(self.event)
        with self.assertRaises(IdentityVerificationError):
            self.verifier.verify(self.event)

    def test_wrong_audience_is_rejected_without_consuming_challenge(self):
        self.proof["audience"] = "another-node"
        with self.assertRaises(IdentityVerificationError):
            self.verifier.verify(self.event)
        self.proof["audience"] = "graph-node-1"
        self.verifier.verify(self.event)

    def test_invalid_signature_does_not_consume_challenge(self):
        self.proof["proofSignatureValid"] = False
        with self.assertRaises(IdentityVerificationError):
            self.verifier.verify(self.event)
        self.proof["proofSignatureValid"] = True
        self.verifier.verify(self.event)

    def test_revocation_unavailable_fails_closed(self):
        verifier = PublisherProofVerifier(
            authorities=self.verifier.authorities,
            profile_verifiers=self.verifier.profile_verifiers,
            credential_resolver=self.verifier.credential_resolver,
            proof_resolver=self.verifier.proof_resolver,
            revocation_checker=lambda ref: None,
            challenges=self.challenges, audience="graph-node-1",
            clock=lambda: self.now,
        )
        with self.assertRaises(IdentityVerificationError):
            verifier.verify(self.event)

    def test_revoked_or_inactive_credential_is_rejected(self):
        self.credential["status"] = "REVOKED"
        with self.assertRaises(IdentityVerificationError):
            self.verifier.verify(self.event)

    def test_unknown_issuer_fails_closed(self):
        self.credential["issuerPid"] = "pid:unknown"
        with self.assertRaises(IdentityVerificationError):
            self.verifier.verify(self.event)

    def test_missing_profile_adapter_fails_closed(self):
        self.verifier.profile_verifiers.clear()
        with self.assertRaises(IdentityVerificationError):
            self.verifier.verify(self.event)

    def test_pid_substitution_is_rejected(self):
        self.event["publisherPid"] = "pid:mallory"
        with self.assertRaises(IdentityVerificationError):
            self.verifier.verify(self.event)

    def test_delegated_issuer_must_be_in_root_hierarchy(self):
        with self.assertRaises(ValueError):
            PublisherProofVerifier(
                authorities={
                    "pid:root": self.verifier.authorities["pid:root"],
                    "pid:orphan": IssuerAuthority(
                        issuer_pid="pid:orphan", namespace="orphaned",
                        public_key=b"delegated-key",
                        proof_profiles=frozenset({"profile:owner-approved"}),
                        parent_issuer_pid="pid:missing",
                    ),
                },
                profile_verifiers=self.verifier.profile_verifiers,
                credential_resolver=self.verifier.credential_resolver,
                proof_resolver=self.verifier.proof_resolver,
                revocation_checker=lambda ref: False,
                challenges=self.challenges, audience="graph-node-1",
                clock=lambda: self.now,
            )


if __name__ == "__main__":
    unittest.main()
