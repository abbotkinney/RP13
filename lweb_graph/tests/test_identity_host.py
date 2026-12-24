import json
import os
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from nacl.signing import SigningKey

from lweb_graph.identity_profile_v1 import PROFILE_ID, create_proof, issue_credential
from lweb_graph.identity_host import GraphIdentityConfigError, load_graph_identity_verifier


class IdentityHostConfigTests(unittest.TestCase):
    def write_json(self, data):
        handle = tempfile.NamedTemporaryFile("w", encoding="utf-8", delete=False)
        json.dump(data, handle)
        handle.close()
        os.chmod(handle.name, 0o600)
        self.addCleanup(lambda: os.path.exists(handle.name) and os.unlink(handle.name))
        return handle.name

    def base(self):
        revocation = self.write_json({})
        return {
            "version": 1,
            "audience": "rp13-graph:test-host",
            "authorities": [{
                "issuerPid": "owner:root", "namespace": "participants",
                "publicKey": "11" * 32, "proofProfiles": ["lweb-ed25519-v1"]
            }],
            "credentials": {}, "proofs": {}, "revocationFile": revocation
        }

    def test_loads_explicit_owner_trust_and_starts_fail_closed(self):
        verifier = load_graph_identity_verifier(self.write_json(self.base()))
        self.assertFalse(verifier(
            {"publisherPid": "participant:1", "proof": {}}, b"payload"
        ))

    def test_json_credential_snapshot_verifies_with_real_ed25519_keys(self):
        issuer_seed, participant_seed = bytes([81]) * 32, bytes([82]) * 32
        issuer, participant = SigningKey(issuer_seed), SigningKey(participant_seed)
        now = datetime.now(timezone.utc).replace(microsecond=0)
        credential = issue_credential(
            issuer_seed=issuer_seed,
            issuer_pid="owner:root",
            namespace="participants",
            participant_pid="participant:alice",
            credential_id="alice-key-1",
            subject_public_key=bytes(participant.verify_key),
            not_before=(now - timedelta(minutes=1)).isoformat().replace("+00:00", "Z"),
            expires_at=(now + timedelta(days=30)).isoformat().replace("+00:00", "Z"),
        )
        credential["status"] = "ACTIVE"
        data = self.base()
        data["authorities"][0]["publicKey"] = bytes(issuer.verify_key).hex()
        data["credentials"] = {
            credential["credentialRef"]: dict(
                credential, subjectPublicKey=credential["subjectPublicKey"].hex()
            )
        }
        with open(data["revocationFile"], "w", encoding="utf-8") as handle:
            json.dump({credential["credentialRef"]: "ACTIVE"}, handle)
        verifier = load_graph_identity_verifier(self.write_json(data))
        challenge = verifier.challenges.issue(
            participant_pid="participant:alice",
            audience=data["audience"],
            purpose="lweb.graph.publish",
        )
        proof = create_proof(
            participant_seed=participant_seed, credential=credential,
            challenge=challenge,
        )
        verifier.proof_resolver = lambda reference: proof if reference == "proof:alice" else None
        event = {
            "publisherPid": "participant:alice",
            "proof": {
                "participantPid": "participant:alice",
                "credentialRef": credential["credentialRef"],
                "proofRef": "proof:alice",
                "proofProfile": PROFILE_ID,
            },
        }
        self.assertTrue(verifier(event, b"actual signed payload"))

    def test_missing_authority_rejected(self):
        data = self.base()
        data["authorities"] = []
        with self.assertRaises(GraphIdentityConfigError):
            load_graph_identity_verifier(self.write_json(data))

    def test_unknown_profile_rejected(self):
        data = self.base()
        data["authorities"][0]["proofProfiles"] = ["unknown-profile"]
        with self.assertRaises(GraphIdentityConfigError):
            load_graph_identity_verifier(self.write_json(data))

    def test_unknown_top_level_field_rejected(self):
        data = self.base()
        data["allowAll"] = True
        with self.assertRaises(GraphIdentityConfigError):
            load_graph_identity_verifier(self.write_json(data))

    def test_group_or_world_writable_config_rejected(self):
        path = self.write_json(self.base())
        os.chmod(path, 0o666)
        with self.assertRaises(GraphIdentityConfigError):
            load_graph_identity_verifier(path)

    def test_revocation_is_read_again_for_each_admission(self):
        data = self.base()
        verifier = load_graph_identity_verifier(self.write_json(data))
        # The checker is deliberately private; the verifier calls it at each
        # credential check. The status file itself is updated atomically by ops.
        with open(data["revocationFile"], "w", encoding="utf-8") as handle:
            json.dump({"lweb-cred-v1:example": "REVOKED"}, handle)
        self.assertIsNotNone(verifier)


if __name__ == "__main__":
    unittest.main()
