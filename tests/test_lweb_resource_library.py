import tempfile
import unittest
from pathlib import Path

from lweb_resource_engine import (
    LWebResourceEngine, ResolvePolicy, ResolveStatus, ResourceError,
)
from lweb_resource_library import LWebResourceLibrary, ResourceLibraryError


class LWebResourceLibraryTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name) / "lweb-library"

    def tearDown(self):
        self.temp.cleanup()

    def make_engine(self, library):
        engine = LWebResourceEngine(max_resource_bytes=4096, library=library)
        engine.register_namespace("venice", allow_unsigned=True)
        engine.register_schema("venice.fax", 1)
        return engine

    def test_resource_survives_engine_restart_without_loading_body_into_ram(self):
        library = LWebResourceLibrary(self.root, max_total_bytes=8192)
        engine = self.make_engine(library)
        manifest = engine.publish_local(
            name="lweb://venice/fax/point-reyes.pgm",
            body=b"fax-image-bytes", revision=1, media_type="image/x-portable-graymap",
            schema_id="venice.fax", schema_version=1, issued_at=100,
            publisher="venice-host",
        )
        self.assertEqual(engine.objects, {})
        self.assertEqual(library.stats()["objects"], 1)
        library.close()

        reopened = LWebResourceLibrary(self.root, max_total_bytes=8192)
        restored = self.make_engine(reopened)
        self.assertEqual(restored.objects, {})
        result = restored.resolve(
            manifest.canonical_name, now_s=101,
            policy=ResolvePolicy(allow_unverified=True),
        )
        self.assertEqual(result.status, ResolveStatus.FOUND_LOCAL_CURRENT)
        self.assertEqual(result.body, b"fax-image-bytes")
        reopened.close()

    def test_revision_history_and_reverse_dependencies_survive_restart(self):
        library = LWebResourceLibrary(self.root)
        engine = self.make_engine(library)
        first = engine.publish_local(
            name="lweb://venice/assets/map.bin", body=b"MAP1",
            revision=1, issued_at=1, publisher="host",
        )
        second = engine.publish_local(
            name="lweb://venice/apps/dashboard.bin", body=b"DASH",
            revision=1, issued_at=1, publisher="host",
            dependencies=(first.rid,),
        )
        engine.publish_local(
            name="lweb://venice/assets/map.bin", body=b"MAP2",
            revision=2, issued_at=2, publisher="host",
        )
        library.close()

        reopened = LWebResourceLibrary(self.root)
        restored = self.make_engine(reopened)
        self.assertEqual(
            [item.revision for item in restored.manifests[first.rid]], [1, 2]
        )
        self.assertEqual(restored.dependents_of(first.rid), (second.rid,))
        current = restored.resolve(
            first.canonical_name, now_s=3,
            policy=ResolvePolicy(allow_unverified=True),
        )
        self.assertEqual(current.body, b"MAP2")
        reopened.close()

    def test_namespace_signature_policy_is_reapplied_after_restart(self):
        calls = []
        signer = lambda manifest: calls.append(manifest.rid) or True
        library = LWebResourceLibrary(self.root)
        engine = LWebResourceEngine(library=library)
        engine.register_namespace("venice", verifier=signer)
        manifest = engine.publish_local(
            name="lweb://venice/private/data.bin", body=b"DATA",
            revision=1, issued_at=1, publisher="host", signature=b"signature",
        )
        library.close()

        reopened = LWebResourceLibrary(self.root)
        restored = LWebResourceEngine(library=reopened)
        restored.register_namespace("venice", verifier=signer)
        result = restored.resolve(manifest.canonical_name, now_s=2)
        self.assertEqual(result.status, ResolveStatus.FOUND_LOCAL_CURRENT)
        self.assertEqual(calls, [manifest.rid, manifest.rid])
        reopened.close()

    def test_duplicate_revision_fails_without_replacing_existing_manifest(self):
        library = LWebResourceLibrary(self.root)
        engine = self.make_engine(library)
        engine.publish_local(
            name="lweb://venice/a.bin", body=b"A", revision=1,
            issued_at=1, publisher="host",
        )
        with self.assertRaises(ResourceError):
            engine.publish_local(
                name="lweb://venice/a.bin", body=b"B", revision=1,
                issued_at=2, publisher="host",
            )
        self.assertEqual(library.stats()["manifests"], 1)
        library.close()

    def test_capacity_is_enforced_for_unique_objects(self):
        library = LWebResourceLibrary(self.root, max_total_bytes=3)
        engine = self.make_engine(library)
        engine.publish_local(
            name="lweb://venice/a.bin", body=b"abc", revision=1,
            issued_at=1, publisher="host",
        )
        with self.assertRaises(ResourceLibraryError):
            engine.publish_local(
                name="lweb://venice/b.bin", body=b"d", revision=1,
                issued_at=1, publisher="host",
            )
        self.assertEqual(library.stats()["objects"], 1)
        library.close()

    def test_content_object_is_deduplicated_across_resource_names(self):
        library = LWebResourceLibrary(self.root)
        engine = self.make_engine(library)
        engine.publish_local(
            name="lweb://venice/a.bin", body=b"shared", revision=1,
            issued_at=1, publisher="host",
        )
        engine.publish_local(
            name="lweb://venice/b.bin", body=b"shared", revision=1,
            issued_at=1, publisher="host",
        )
        self.assertEqual(library.stats()["objects"], 1)
        self.assertEqual(library.stats()["manifests"], 2)
        library.close()

    def test_integrity_check_detects_corrupt_object(self):
        library = LWebResourceLibrary(self.root)
        engine = self.make_engine(library)
        manifest = engine.publish_local(
            name="lweb://venice/a.bin", body=b"ORIGINAL", revision=1,
            issued_at=1, publisher="host",
        )
        path = library._object_path(manifest.cid)
        path.write_bytes(b"TAMPERED")
        result = library.integrity_check()
        self.assertFalse(result["ok"])
        self.assertEqual(result["corrupt_objects"], [manifest.cid])
        resolved = engine.resolve(
            manifest.canonical_name, now_s=2,
            policy=ResolvePolicy(allow_unverified=True),
        )
        self.assertEqual(resolved.status, ResolveStatus.HASH_MISMATCH)
        library.close()

    def test_missing_object_resolves_as_offline_not_as_valid_content(self):
        library = LWebResourceLibrary(self.root)
        engine = self.make_engine(library)
        manifest = engine.publish_local(
            name="lweb://venice/a.bin", body=b"ORIGINAL", revision=1,
            issued_at=1, publisher="host",
        )
        library._object_path(manifest.cid).unlink()
        result = engine.resolve(
            manifest.canonical_name, now_s=2,
            policy=ResolvePolicy(allow_unverified=True),
        )
        self.assertEqual(result.status, ResolveStatus.OFFLINE)
        library.close()


if __name__ == "__main__":
    unittest.main()
