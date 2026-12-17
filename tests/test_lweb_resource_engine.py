import hashlib
import unittest

import rp13_codec as codec
from rp13_engine import UnifiedRP13Engine
from lweb_resource_engine import (
    LWebResourceEngine,
    ResolvePolicy,
    ResolveStatus,
    ResourceError,
)


class LWebResourceEngineTests(unittest.TestCase):
    def setUp(self):
        self.resources = LWebResourceEngine(max_resource_bytes=4096)
        self.resources.register_namespace("venice", allow_unsigned=True)
        self.resources.register_schema("venice.status", 1)

    def publish(self, name="lweb://venice/status/board", body=b"OPEN",
                revision=1, expires_at=5000, schema_id="venice.status",
                schema_version=1, dependencies=(), issued_at=1000):
        return self.resources.publish_local(
            name=name, body=body, revision=revision,
            media_type="text/plain", schema_id=schema_id,
            schema_version=schema_version, issued_at=issued_at,
            expires_at=expires_at, publisher="venice-test",
            dependencies=dependencies,
        )

    def test_canonical_name_and_rid_are_deterministic(self):
        a = self.resources.canonicalize("lweb://VENICE/status/board")
        b = self.resources.canonicalize("lweb://venice/status/board")
        self.assertEqual(a, b)
        self.assertEqual(self.resources.rid_for(a), hashlib.sha256(a.encode()).hexdigest())

    def test_rejects_ambiguous_or_traversal_names(self):
        for name in (
            "https://venice/status/board",
            "lweb://venice/a/../secret",
            "lweb://venice//secret",
            "lweb://venice/a%2fsecret",
            "lweb://venice/a\\\\secret",
        ):
            with self.subTest(name=name):
                with self.assertRaises(ResourceError):
                    self.resources.canonicalize(name)

    def test_local_current_hit_verifies_content_and_manifest(self):
        manifest = self.publish(body=b"OPEN")
        result = self.resources.resolve(
            manifest.canonical_name, now_s=2000,
            policy=ResolvePolicy(allow_unverified=True),
        )
        self.assertEqual(result.status, ResolveStatus.FOUND_LOCAL_CURRENT)
        self.assertEqual(result.body, b"OPEN")
        self.assertEqual(result.cid, hashlib.sha256(b"OPEN").hexdigest())
        self.assertEqual(result.rid, manifest.rid)
        self.assertEqual(result.provenance, "local-cache")

    def test_unsigned_manifest_requires_explicit_test_policy(self):
        manifest = self.publish()
        denied = self.resources.resolve(manifest.canonical_name, now_s=2000)
        self.assertEqual(denied.status, ResolveStatus.UNTRUSTED_PUBLISHER)
        allowed = self.resources.resolve(
            manifest.canonical_name, now_s=2000,
            policy=ResolvePolicy(allow_unverified=True),
        )
        self.assertEqual(allowed.status, ResolveStatus.FOUND_LOCAL_CURRENT)
        self.assertEqual(allowed.verification, "UNSIGNED_TEST_NAMESPACE")

    def test_stale_content_requires_explicit_allow_stale(self):
        manifest = self.publish(expires_at=1500)
        denied = self.resources.resolve(
            manifest.canonical_name, now_s=1500,
            policy=ResolvePolicy(allow_unverified=True),
        )
        self.assertEqual(denied.status, ResolveStatus.EXPIRED)
        allowed = self.resources.resolve(
            manifest.canonical_name, now_s=1500,
            policy=ResolvePolicy(allow_unverified=True, allow_stale=True),
        )
        self.assertEqual(allowed.status, ResolveStatus.FOUND_LOCAL_STALE)
        self.assertEqual(allowed.freshness, "stale")

    def test_schema_and_size_are_checked_before_return(self):
        manifest = self.publish()
        too_small = self.resources.resolve(
            manifest.canonical_name, now_s=2000,
            policy=ResolvePolicy(allow_unverified=True, max_bytes=2),
        )
        self.assertEqual(too_small.status, ResolveStatus.RESOURCE_TOO_LARGE)
        self.resources.schemas.clear()
        unsupported = self.resources.resolve(
            manifest.canonical_name, now_s=2000,
            policy=ResolvePolicy(allow_unverified=True),
        )
        self.assertEqual(unsupported.status, ResolveStatus.SCHEMA_UNSUPPORTED)

    def test_namespace_policy_and_missing_adapter_are_explicit(self):
        manifest = self.publish()
        denied = self.resources.resolve(
            manifest.canonical_name, now_s=2000,
            policy=ResolvePolicy(allow_unverified=True,
                                 allowed_authorities=frozenset({"community"})),
        )
        self.assertEqual(denied.status, ResolveStatus.UNAUTHORIZED)
        missing = self.resources.resolve(
            "lweb://venice/status/missing", now_s=2000,
            policy=ResolvePolicy(allow_peer=True, allow_gateway=True),
        )
        self.assertEqual(missing.status, ResolveStatus.OFFLINE)

    def test_monotonic_manifest_revisions_and_reverse_dependencies(self):
        first = self.publish()
        dependent_name = "lweb://venice/views/home"
        dependent = self.publish(
            name=dependent_name, body=b"VIEW", revision=1,
            dependencies=(first.rid,),
        )
        self.assertEqual(self.resources.dependents_of(first.rid), (dependent.rid,))
        with self.assertRaises(ResourceError):
            self.publish(revision=1, body=b"CHANGED")

    def test_resource_name_binding_requires_an_applied_rp13_event(self):
        anchors = codec.pack_anchor(339872400, -1184491600)
        rp = UnifiedRP13Engine(anchors)
        rp.register_template(1, slots={1, 2}, actions={1})
        resource = self.publish()
        self.resources.bind_rp13_slot(7, 1, 2, resource.canonical_name)

        hello = codec.pack_hello(7, 0x000F, rp.anchor_hash, 1)
        opened = codec.pack_web_open(1, 1, 7, 0, 0, "home")
        patch = codec.pack_web_patch_ex(7, 1, 2, "READY!")
        self.assertTrue(rp.process_frame(
            hello, now_ms=1000, peer_context={"node_id": 7}).accepted)
        self.assertTrue(rp.process_frame(
            opened, now_ms=1010, peer_context={"node_id": 7}).accepted)
        event = rp.process_frame(
            patch, now_ms=1020, peer_context={"node_id": 7})
        self.assertTrue(event.accepted)
        resolved = self.resources.resolve_rp13_event(
            event, now_s=2000, policy=ResolvePolicy(allow_unverified=True))
        self.assertEqual(resolved.status, ResolveStatus.FOUND_LOCAL_CURRENT)
        self.assertEqual(resolved.body, b"OPEN")

    def test_rejected_rp13_event_cannot_trigger_resource_resolution(self):
        rejected = type("Rejected", (), {
            "accepted": False,
            "outcome": None,
        })()
        result = self.resources.resolve_rp13_event(rejected, now_s=2000)
        self.assertEqual(result.status, ResolveStatus.RP13_EVENT_REJECTED)

    def test_missing_rp13_slot_binding_is_not_guessed(self):
        anchors = codec.pack_anchor(339872400, -1184491600)
        rp = UnifiedRP13Engine(anchors)
        rp.register_template(1, slots={1, 2}, actions={1})
        rp.process_frame(codec.pack_hello(7, 0x000F, rp.anchor_hash, 1),
                         now_ms=1000, peer_context=7)
        rp.process_frame(codec.pack_web_open(1, 1, 7, 0, 0, "home"),
                         now_ms=1010, peer_context=7)
        event = rp.process_frame(codec.pack_web_patch_ex(7, 1, 2, "READY!"),
                                 now_ms=1020, peer_context=7)
        result = self.resources.resolve_rp13_event(event, now_s=2000)
        self.assertEqual(result.status, ResolveStatus.RESOURCE_BINDING_MISSING)


    def test_tampered_local_object_is_rejected(self):
        manifest = self.publish(body=b"ORIGINAL")
        self.resources.objects[manifest.cid] = b"TAMPERED"
        result = self.resources.resolve(
            manifest.canonical_name, now_s=2000,
            policy=ResolvePolicy(allow_unverified=True),
        )
        self.assertEqual(result.status, ResolveStatus.HASH_MISMATCH)

    def test_future_manifest_and_invalid_budget_are_rejected(self):
        manifest = self.publish(issued_at=1000)
        future = self.resources.resolve(
            manifest.canonical_name, now_s=999,
            policy=ResolvePolicy(allow_unverified=True),
        )
        self.assertEqual(future.status, ResolveStatus.INVALID_MANIFEST)
        bad_budget = self.resources.resolve(
            manifest.canonical_name, now_s=2000,
            policy=ResolvePolicy(allow_unverified=True, max_bytes=-1),
        )
        self.assertEqual(bad_budget.status, ResolveStatus.INVALID_MANIFEST)

    def test_dependency_cycle_is_rejected(self):
        first = self.publish(name="lweb://venice/graph/a", body=b"A")
        second = self.publish(
            name="lweb://venice/graph/b", body=b"B", dependencies=(first.rid,)
        )
        with self.assertRaises(ResourceError):
            self.resources.publish_local(
                name=first.canonical_name, body=b"A2", revision=2,
                media_type="text/plain", schema_id="venice.status",
                schema_version=1, issued_at=2000, expires_at=6000,
                publisher="venice-test", dependencies=(second.rid,),
            )


if __name__ == "__main__":
    unittest.main()
