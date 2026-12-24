import json
import os
import tempfile
import unittest

from lweb_graph.identity_host import GraphIdentityConfigError, load_graph_identity_verifier


class IdentityHostConfigTests(unittest.TestCase):
    def write_config(self, data):
        handle = tempfile.NamedTemporaryFile("w", encoding="utf-8", delete=False)
        json.dump(data, handle)
        handle.close()
        os.chmod(handle.name, 0o600)
        self.addCleanup(lambda: os.path.exists(handle.name) and os.unlink(handle.name))
        return handle.name

    def base(self):
        return {
            "version": 1,
            "audience": "rp13-graph:test-host",
            "authorities": [{
                "issuerPid": "owner:root", "namespace": "participants",
                "publicKey": "11" * 32, "proofProfiles": ["lweb-ed25519-v1"]
            }],
            "credentials": {}, "proofs": {}, "revocationFile": self.write_revocations()
        }

    def test_loads_explicit_owner_trust_and_starts_fail_closed(self):
        verifier = load_graph_identity_verifier(self.write_config(self.base()))
        self.assertFalse(verifier(
            {"publisherPid": "participant:1", "proof": {}}, b"payload"
        ))

    def test_missing_authority_rejected(self):
        data = self.base()
        data["authorities"] = []
        with self.assertRaises(GraphIdentityConfigError):
            load_graph_identity_verifier(self.write_config(data))

    def test_unknown_profile_rejected(self):
        data = self.base()
        data["authorities"][0]["proofProfiles"] = ["unknown-profile"]
        with self.assertRaises(GraphIdentityConfigError):
            load_graph_identity_verifier(self.write_config(data))

    def test_unknown_top_level_field_rejected(self):
        data = self.base()
        data["allowAll"] = True
        with self.assertRaises(GraphIdentityConfigError):
            load_graph_identity_verifier(self.write_config(data))

    def test_group_or_world_writable_config_rejected(self):
        path = self.write_config(self.base())
        os.chmod(path, 0o666)
        with self.assertRaises(GraphIdentityConfigError):
            load_graph_identity_verifier(path)


if __name__ == "__main__":
    unittest.main()
