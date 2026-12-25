import json
import os
import pathlib
import sys
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "codex"))
if os.environ.get("RP13_DIR"):
    sys.path.insert(0, os.environ["RP13_DIR"])

import codex
from lweb_map_runtime import LWebMapRuntime
from lweb_resource_engine import LWebResourceEngine, ResolvePolicy, ResolveStatus
from rp13_codec import pack_anchor
from rp13_engine import UnifiedRP13Engine


class ResourceReversePointerMNPTests(unittest.TestCase):
    def make_resource_engine(self):
        engine = LWebResourceEngine()
        engine.register_namespace("venice", allow_unsigned=True)
        dependency = engine.publish_local(
            name="lweb://venice/shared/config",
            body=b"shared configuration",
            revision=1,
            issued_at=1,
            publisher="node-a",
        )
        dependent = engine.publish_local(
            name="lweb://venice/apps/dashboard",
            body=b"dashboard bundle",
            revision=1,
            issued_at=1,
            publisher="node-a",
            dependencies=(dependency.rid,),
        )
        return engine, dependency, dependent

    def make_runtime(self, resources):
        return LWebMapRuntime(
            UnifiedRP13Engine(pack_anchor(339872400, -1184491600)),
            resources,
        )

    def test_resource_engine_reverse_index_projects_backlink_into_topology(self):
        resources, dependency, dependent = self.make_resource_engine()
        runtime = self.make_runtime(resources)

        snapshot = runtime.project_resource_reverse_pointers()
        backlink = next(
            link for link in snapshot["links"]
            if link["kind"] == "resource-reverse-pointer"
        )
        self.assertEqual(backlink["from"], f"resource:{dependency.rid}")
        self.assertEqual(backlink["to"], f"resource:{dependent.rid}")
        self.assertEqual(backlink["authorization"], "not-authorized")
        self.assertEqual(backlink["state"], "discovered")
        self.assertEqual(
            resources.dependents_of(dependency.rid),
            (dependent.rid,),
        )

    def test_projection_is_idempotent_and_does_not_advance_revision(self):
        resources, _dependency, _dependent = self.make_resource_engine()
        runtime = self.make_runtime(resources)

        first = runtime.project_resource_reverse_pointers()
        revision = first["revision"]
        second = runtime.project_resource_reverse_pointers()

        self.assertEqual(second["revision"], revision)
        self.assertEqual(second["nodes"], first["nodes"])
        self.assertEqual(second["links"], first["links"])

    def test_latest_manifest_revision_removes_obsolete_reverse_pointer(self):
        resources, dependency, dependent = self.make_resource_engine()
        runtime = self.make_runtime(resources)
        before = runtime.project_resource_reverse_pointers()
        self.assertTrue(any(
            link["kind"] == "resource-reverse-pointer"
            for link in before["links"]
        ))
        resources.publish_local(
            name="lweb://venice/apps/dashboard",
            body=b"dashboard v2 without the shared config",
            revision=2,
            issued_at=2,
            publisher="node-a",
            dependencies=(),
        )
        self.assertEqual(resources.dependents_of(dependency.rid), ())
        after = runtime.project_resource_reverse_pointers()
        self.assertFalse(any(
            link["kind"] == "resource-reverse-pointer"
            for link in after["links"]
        ))

    def test_dependency_cycle_check_uses_highest_manifest_revision(self):
        resources, dependency, dependent = self.make_resource_engine()

        resources.publish_local(
            name=dependent.canonical_name,
            body=b"dashboard v2 without the shared config",
            revision=2,
            issued_at=2,
            publisher="node-a",
            dependencies=(),
        )

        # Storage order is not an authority: revision 2 is the latest even if
        # a library returns its manifest history in a different order.
        resources.manifests[dependent.rid].reverse()
        updated = resources.publish_local(
            name=dependency.canonical_name,
            body=b"shared configuration v2",
            revision=2,
            issued_at=2,
            publisher="node-a",
            dependencies=(dependent.rid,),
        )

        self.assertEqual(updated.dependencies, (dependent.rid,))
        self.assertEqual(resources.dependents_of(dependent.rid), (dependency.rid,))

    def test_reverse_pointer_survives_codex_mnp_round_trip_and_resolves_locally(self):
        source_resources, dependency, dependent = self.make_resource_engine()
        source = self.make_runtime(source_resources)
        bundle = source.export_mnp_resource_bundle()

        # The MNP semantic bundle travels as a named Codex profile. RP13 bytes
        # and opcodes are not changed; the receiver imports into its shared map.
        batch = codex.encode([("mnp/1", json.dumps(bundle, separators=(",", ":")).encode())])

        receiver_resources = LWebResourceEngine()
        receiver_resources.register_namespace("venice", allow_unsigned=True)
        receiver_resources.publish_local(
            name="lweb://venice/shared/config",
            body=b"shared configuration",
            revision=1,
            issued_at=1,
            publisher="node-b",
        )
        receiver = self.make_runtime(receiver_resources)
        result = codex.dispatch(receiver, batch, now_ms=2000)

        self.assertIsNone(result["error"])
        self.assertTrue(result["results"][0]["accepted"])
        self.assertEqual(result["results"][0]["reason"], "imported")

        dependency_node = receiver.nodes[f"mnp:{dependency.rid}"]
        self.assertEqual(dependency_node["metadata"]["canonical_name"],
                         "lweb://venice/shared/config")
        backlink = next(
            link for link in receiver.links.values()
            if link["kind"] == "resource-reverse-pointer"
        )
        self.assertEqual(backlink["from"], f"mnp:{dependency.rid}")
        self.assertEqual(backlink["to"], f"mnp:{dependent.rid}")
        self.assertEqual(backlink["authorization"], "not-authorized")
        self.assertEqual(backlink["state"], "discovered")

        resolved = receiver.resolve_mnp_resource_pointer(
            f"mnp:{dependency.rid}",
            now_s=2,
            policy=ResolvePolicy(allow_unverified=True),
        )
        self.assertEqual(resolved.status, ResolveStatus.FOUND_LOCAL_CURRENT)
        self.assertEqual(resolved.body, b"shared configuration")
        self.assertEqual(resolved.rid, dependency.rid)

    def test_pointer_metadata_cannot_rebind_an_existing_mnp_node_id(self):
        source_resources, dependency, dependent = self.make_resource_engine()
        source = self.make_runtime(source_resources)
        bundle = source.export_mnp_resource_bundle()
        pointer = next(node for node in bundle["nodes"] if node["id"] == dependency.rid)
        pointer["metadata"]["canonical_name"] = dependent.canonical_name
        pointer["metadata"]["rid"] = dependent.rid

        receiver = self.make_runtime(source_resources)
        receiver.import_mnp(bundle, now_ms=2000)
        with self.assertRaisesRegex(ValueError, "node ID does not match"):
            receiver.resolve_mnp_resource_pointer(
                f"mnp:{dependency.rid}",
                now_s=2,
                policy=ResolvePolicy(allow_unverified=True),
            )

    def test_pointer_metadata_must_match_local_content_revision(self):
        source_resources, dependency, _dependent = self.make_resource_engine()
        source = self.make_runtime(source_resources)
        bundle = source.export_mnp_resource_bundle()
        pointer = next(node for node in bundle["nodes"] if node["id"] == dependency.rid)
        pointer["metadata"]["cid"] = "sha256:" + ("0" * 64)

        receiver = self.make_runtime(source_resources)
        receiver.import_mnp(bundle, now_ms=2000)
        with self.assertRaisesRegex(ValueError, "CID does not match"):
            receiver.resolve_mnp_resource_pointer(
                f"mnp:{dependency.rid}",
                now_s=2,
                policy=ResolvePolicy(allow_unverified=True),
            )

    def test_pointer_metadata_must_match_local_manifest_revision(self):
        source_resources, dependency, _dependent = self.make_resource_engine()
        source = self.make_runtime(source_resources)
        bundle = source.export_mnp_resource_bundle()
        pointer = next(node for node in bundle["nodes"] if node["id"] == dependency.rid)
        pointer["metadata"]["revision"] += 1

        receiver = self.make_runtime(source_resources)
        receiver.import_mnp(bundle, now_ms=2000)
        with self.assertRaisesRegex(ValueError, "revision does not match"):
            receiver.resolve_mnp_resource_pointer(
                f"mnp:{dependency.rid}",
                now_s=2,
                policy=ResolvePolicy(allow_unverified=True),
            )

    def test_pointer_metadata_cannot_redirect_a_different_rid(self):
        source_resources, dependency, _ = self.make_resource_engine()
        source = self.make_runtime(source_resources)
        bundle = source.export_mnp_resource_bundle()
        next(node for node in bundle["nodes"] if node["id"] == dependency.rid)["metadata"]["rid"] = "0" * 64
        receiver = self.make_runtime(source_resources)
        receiver.import_mnp(bundle, now_ms=2000)
        with self.assertRaisesRegex(ValueError, "does not match"):
            receiver.resolve_mnp_resource_pointer(
                f"mnp:{dependency.rid}",
                now_s=2,
                policy=ResolvePolicy(allow_unverified=True),
            )


if __name__ == "__main__":
    unittest.main()
