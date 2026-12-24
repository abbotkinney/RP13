import unittest
from datetime import datetime, timezone
from nacl.signing import SigningKey
from lweb_graph.identity import ChallengeStore, IdentityVerificationError, IssuerAuthority, PublisherProofVerifier
from lweb_graph.identity_profile_v1 import PROFILE_ID, Ed25519LWebIdentityProfileV1, create_proof, issue_credential


class PublisherProofVerifierTests(unittest.TestCase):
    def setUp(self):
        self.now = datetime(2026,12,24,12,0,tzinfo=timezone.utc)
        self.issuer_seed, self.subject_seed = bytes([51])*32, bytes([61])*32
        issuer, subject = SigningKey(self.issuer_seed), SigningKey(self.subject_seed)
        self.challenges = ChallengeStore()
        self.challenge = self.challenges.issue(participant_pid="pid:alice", audience="graph-node-1",
            purpose="lweb.graph.publish", now=self.now)
        self.credential = issue_credential(issuer_seed=self.issuer_seed, issuer_pid="pid:root",
            namespace="participants", participant_pid="pid:alice", credential_id="alice-1",
            subject_public_key=bytes(subject.verify_key), not_before="2026-12-24T11:59:00Z",
            expires_at="2027-12-24T11:59:00Z")
        self.credential["status"] = "ACTIVE"
        self.proof = create_proof(participant_seed=self.subject_seed, credential=self.credential,
            challenge=self.challenge, expires_at="2026-12-24T12:02:00Z")
        self.event = {"publisherPid":"pid:alice","proof":{"participantPid":"pid:alice",
            "credentialRef":self.credential["credentialRef"],"proofRef":"proof:alice","proofProfile":PROFILE_ID}}
        self.verifier = PublisherProofVerifier(authorities={"pid:root":IssuerAuthority(
            issuer_pid="pid:root",namespace="participants",public_key=bytes(issuer.verify_key),
            proof_profiles=frozenset({PROFILE_ID}))},
            profile_verifiers={PROFILE_ID:Ed25519LWebIdentityProfileV1()},
            credential_resolver=lambda ref:self.credential if ref==self.credential["credentialRef"] else None,
            proof_resolver=lambda ref:self.proof if ref=="proof:alice" else None,
            revocation_checker=lambda ref:False,challenges=self.challenges,audience="graph-node-1",
            clock=lambda:self.now)

    def test_real_ed25519_credential_and_proof_admitted(self):
        self.verifier.verify(self.event)

    def test_replay_rejected(self):
        self.verifier.verify(self.event)
        with self.assertRaises(IdentityVerificationError): self.verifier.verify(self.event)

    def test_wrong_audience_rejected_without_consuming_challenge(self):
        self.proof["audience"]="other"
        with self.assertRaises(IdentityVerificationError): self.verifier.verify(self.event)
        self.proof["audience"]="graph-node-1"
        self.verifier.verify(self.event)

    def test_invalid_signature_does_not_consume_challenge(self):
        self.proof["participantSignature"]="A"*86
        with self.assertRaises(IdentityVerificationError): self.verifier.verify(self.event)
        self.proof=create_proof(participant_seed=self.subject_seed,credential=self.credential,
            challenge=self.challenge,expires_at="2026-12-24T12:02:00Z")
        self.verifier.verify(self.event)

    def test_revocation_unknown_fails_closed(self):
        v=PublisherProofVerifier(authorities=self.verifier.authorities,
            profile_verifiers=self.verifier.profile_verifiers,credential_resolver=self.verifier.credential_resolver,
            proof_resolver=self.verifier.proof_resolver,revocation_checker=lambda ref:None,
            challenges=self.challenges,audience="graph-node-1",clock=lambda:self.now)
        with self.assertRaises(IdentityVerificationError): v.verify(self.event)

    def test_revoked_credential_rejected(self):
        self.credential["status"]="REVOKED"
        with self.assertRaises(IdentityVerificationError): self.verifier.verify(self.event)

    def test_unknown_issuer_rejected(self):
        self.credential["issuerPid"]="pid:unknown"
        with self.assertRaises(IdentityVerificationError): self.verifier.verify(self.event)

    def test_pid_substitution_rejected(self):
        self.event["publisherPid"]="pid:mallory"
        with self.assertRaises(IdentityVerificationError): self.verifier.verify(self.event)


if __name__ == "__main__": unittest.main()
