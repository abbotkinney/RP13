import unittest
from datetime import datetime, timezone
from nacl.signing import SigningKey
from lweb_graph.identity_profile_v1 import (
    PROFILE_ID, Ed25519LWebIdentityProfileV1, ProfileFormatError,
    canonical_credential, canonical_proof, create_proof, issue_credential,\n    sign_graph_event, verify_graph_event_signature,
)


class IdentityProfileV1Tests(unittest.TestCase):
    def setUp(self):
        self.issuer_seed, self.subject_seed = bytes([11])*32, bytes([22])*32
        self.issuer_key, self.subject_key = SigningKey(self.issuer_seed), SigningKey(self.subject_seed)
        self.profile = Ed25519LWebIdentityProfileV1()
        self.credential = issue_credential(
            issuer_seed=self.issuer_seed, issuer_pid="pid:root", namespace="participants",
            participant_pid="pid:alice", credential_id="alice-1",
            subject_public_key=bytes(self.subject_key.verify_key),
            not_before="2026-12-24T11:59:00Z", expires_at="2027-12-24T11:59:00Z")
        self.challenge = {"challengeId":"c1","participantPid":"pid:alice",
            "audience":"graph-1","purpose":"lweb.graph.publish","nonce":"server-random-nonce",
            "issuedAt":"2026-12-24T12:00:00Z","expiresAt":"2026-12-24T12:02:00+00:00"}
        self.proof = create_proof(participant_seed=self.subject_seed, credential=self.credential,
            challenge=self.challenge)

    def test_real_credential_signature(self):
        self.assertTrue(self.profile.verify_credential(self.credential, bytes(self.issuer_key.verify_key)))

    def test_tampered_credential_rejected(self):
        changed = dict(self.credential, participantPid="pid:mallory")
        self.assertFalse(self.profile.verify_credential(changed, bytes(self.issuer_key.verify_key)))

    def test_wrong_issuer_key_rejected(self):
        self.assertFalse(self.profile.verify_credential(self.credential, bytes(SigningKey(bytes([33])*32).verify_key)))

    def test_credential_reference_binds_signature(self):
        changed = dict(self.credential, credentialRef="lweb-cred-v1:"+"0"*64)
        self.assertFalse(self.profile.verify_credential(changed, bytes(self.issuer_key.verify_key)))

    def test_real_proof_of_possession(self):
        self.assertTrue(self.profile.verify_proof(self.proof, self.credential))

    def test_tampered_proof_rejected(self):
        self.assertFalse(self.profile.verify_proof(dict(self.proof, audience="other"), self.credential))

    def test_graph_event_signature_binds_payload_and_proof(self):
        event = {
            "topic": {"namespace": "demo", "name": "updates"},
            "kind": "note", "payload": b"original",
            "contentType": "text/plain", "createdAt": "2026-12-24T12:00:00Z",
            "expiresAt": None, "publisherPid": "pid:alice",
        }
        signature = sign_graph_event(
            participant_seed=self.subject_seed, event=event, proof=self.proof
        )
        signed = dict(event, eventSignature=signature)
        self.assertTrue(verify_graph_event_signature(signed, self.proof, self.credential))
        tampered = dict(signed, payload=b"replaced")
        self.assertFalse(verify_graph_event_signature(tampered, self.proof, self.credential))
        changed_proof = dict(self.proof, audience="other")
        self.assertFalse(verify_graph_event_signature(signed, changed_proof, self.credential))

    def test_wrong_subject_key_cannot_sign(self):
        with self.assertRaises(ProfileFormatError):
            create_proof(participant_seed=bytes([44])*32, credential=self.credential,
                challenge=self.challenge)

    def test_proof_lifetime_bounded(self):
        with self.assertRaises(ProfileFormatError):
            canonical_proof(dict(self.proof, expiresAt="2026-12-24T12:06:00Z"))

    def test_credential_lifetime_bounded(self):
        with self.assertRaises(ProfileFormatError):
            canonical_credential(dict(self.credential, expiresAt="2028-12-24T11:59:00Z"))

    def test_profile_id_is_fixed(self):
        self.assertEqual(PROFILE_ID, "lweb-ed25519-v1")
        self.assertFalse(self.profile.verify_credential(dict(self.credential, proofProfile="other"),
            bytes(self.issuer_key.verify_key)))


if __name__ == "__main__":
    unittest.main()
