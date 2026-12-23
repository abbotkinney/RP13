import unittest
from types import SimpleNamespace

from nacl.signing import SigningKey

from phonecian_resource_signing import PhonecianResourceSigner


class PhonecianResourceSignerTests(unittest.TestCase):
    def manifest(self, signer, signature=None):
        return SimpleNamespace(
            rid="11" * 32,
            cid="22" * 32,
            size=128,
            revision=1,
            issued_at=100,
            expires_at=700,
            publisher=signer.publisher,
            dependencies=(),
            schema_id=None,
            schema_version=None,
            signature=signature,
        )

    def test_signs_and_verifies_existing_phonecian_resource_manifest_profile(self):
        signer = PhonecianResourceSigner(bytes([31]) * 32)
        manifest = self.manifest(signer)
        manifest.signature = signer.sign_manifest(manifest)
        self.assertEqual(len(manifest.signature), 96)
        self.assertTrue(signer.verify_manifest(manifest))

    def test_python_signature_matches_pinned_phonecian_rust_vector(self):
        signer = PhonecianResourceSigner(bytes([31]) * 32)
        manifest = self.manifest(signer)
        manifest.rid = "11" * 32
        manifest.cid = "22" * 32
        manifest.size = 128
        manifest.revision = 1
        manifest.issued_at = 100
        manifest.expires_at = 700
        self.assertEqual(
            signer.public_key.hex(),
            "43046bfe4092b3e94994eada15dcc20d8aaa07b658fd3954eb8e0efb8bdca5de",
        )
        self.assertEqual(
            signer.sign_manifest(manifest)[32:].hex(),
            "afc323d307a766bd89b1f40dc630a966d2b76270bdb8293ed841212397c4bf41c9921876639d4c9b8fd360fce516121a611ee86afccd82c68ffba26dd7092001",
        )

    def test_content_or_revision_change_invalidates_signature(self):
        signer = PhonecianResourceSigner(bytes([32]) * 32)
        manifest = self.manifest(signer)
        manifest.signature = signer.sign_manifest(manifest)
        changed = self.manifest(signer, manifest.signature)
        changed.cid = "33" * 32
        self.assertFalse(signer.verify_manifest(changed))

    def test_rejects_all_zero_key_and_signature(self):
        manifest = self.manifest(PhonecianResourceSigner(bytes([33]) * 32),
                                 bytes(96))
        manifest.signature = bytes(32) + bytes(64)
        manifest.publisher = "phonecian:" + bytes(16).hex()
        self.assertFalse(PhonecianResourceSigner.verify_manifest(manifest))

    def test_rejects_uncovered_lweb_metadata_in_this_profile(self):
        signer = PhonecianResourceSigner(bytes([34]) * 32)
        manifest = self.manifest(signer)
        manifest.signature = signer.sign_manifest(manifest)
        manifest.dependencies = ("44" * 32,)
        self.assertFalse(signer.verify_manifest(manifest))


if __name__ == "__main__":
    unittest.main()
