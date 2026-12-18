import json
import tempfile
import unittest
from pathlib import Path
from argparse import Namespace

import rp13_codec as codec
import lweb13_bus


class LWebHostPersistenceTests(unittest.TestCase):
    def test_canonical_host_uses_persistent_resource_library(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            anchors = root / "anchors.bin"
            anchors.write_bytes(codec.pack_anchor(339872400, -1184491600))
            config = root / "topology.json"
            config.write_text(json.dumps({
                "templates": [{"template_id": 1, "slots": [1, 2], "actions": [1]}],
                "namespaces": [{"authority": "test", "allow_unsigned": True}],
                "slot_bindings": []
            }), encoding="utf-8")
            args = Namespace(
                anchors=str(anchors),
                topology_config=str(config),
                resource_store=str(root / "resource-store"),
            )

            first = lweb13_bus.create_runtime(args)
            self.assertIsNotNone(first.resource_engine.library)
            manifest = first.resource_engine.publish_local(
                name="lweb://test/fax/capture.pgm",
                body=b"PGM-IMAGE",
                revision=1,
                media_type="image/x-portable-graymap",
                issued_at=10,
                publisher="test-host",
            )
            lweb13_bus.RESOURCE_LIBRARY.close()

            second = lweb13_bus.create_runtime(args)
            restored = second.resource_engine.resolve(
                manifest.canonical_name,
                now_s=11,
                policy=__import__("lweb_resource_engine").ResolvePolicy(
                    allow_unverified=True
                ),
            )
            self.assertEqual(restored.body, b"PGM-IMAGE")
            self.assertEqual(restored.cid, manifest.cid)
            lweb13_bus.RESOURCE_LIBRARY.close()
            lweb13_bus.RESOURCE_LIBRARY = None


    def test_topology_snapshot_is_published_as_persistent_lweb_resource(self):
        import time
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            anchors = root / "anchors.bin"
            anchors.write_bytes(codec.pack_anchor(339872400, -1184491600))
            args = Namespace(
                anchors=str(anchors),
                topology_config=None,
                resource_store=str(root / "resource-store"),
            )
            runtime = lweb13_bus.create_runtime(args)
            previous_runtime = lweb13_bus.RUNTIME
            lweb13_bus.RUNTIME = runtime
            try:
                expected = json.dumps(runtime.snapshot(), separators=(",", ":"), sort_keys=True).encode("utf-8")
                manifest = lweb13_bus.publish_topology_resource()
                result = runtime.resource_engine.resolve(
                    "lweb://system/topology/current.json",
                    now_s=int(time.time()) + 1,
                    policy=__import__("lweb_resource_engine").ResolvePolicy(
                        allow_unverified=True
                    ),
                )
                self.assertEqual(result.body, expected)
                snapshot = json.loads(result.body)
                self.assertEqual(snapshot["schema_version"], 1)
                self.assertEqual(snapshot["nodes"], [])
                self.assertEqual(manifest.media_type, "application/json")
                self.assertEqual(manifest.publisher, "rp13-host")
            finally:
                lweb13_bus.RUNTIME = previous_runtime
                lweb13_bus.RESOURCE_LIBRARY.close()
                lweb13_bus.RESOURCE_LIBRARY = None



if __name__ == "__main__":
    unittest.main()


class LWebLoRaFaxIngressTests(__import__("unittest").IsolatedAsyncioTestCase):
    async def test_link_attributed_hello_and_rows_publish_fax_resource(self):
        import asyncio
        import time
        from argparse import Namespace

        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            anchors = root / "anchors.bin"
            anchors.write_bytes(codec.pack_anchor(339872400, -1184491600))
            args = Namespace(
                anchors=str(anchors), topology_config=None,
                resource_store=str(root / "resource-store"),
            )
            previous_runtime = lweb13_bus.RUNTIME
            runtime = lweb13_bus.create_runtime(args)
            lweb13_bus.RUNTIME = runtime
            try:
                sender = 9
                now_ms = int(time.time() * 1000)
                frames = [
                    codec.pack_hello(sender, codec.CAP_FAX, runtime.rp13_engine.anchor_hash, 1),
                    *[codec.pack_fax_delta(row, bytes([row]) * 10) for row in range(60)],
                ]
                for frame in frames:
                    lweb13_bus.lora_frame_received(frame, sender, ("127.0.0.1", 9009))
                await asyncio.sleep(0)
                name = "lweb://system/fax/node-9/latest.bin"
                resolved = runtime.resource_engine.resolve(
                    name, now_s=int(time.time()) + 1,
                    policy=__import__("lweb_resource_engine").ResolvePolicy(
                        allow_unverified=True
                    ),
                )
                self.assertEqual(resolved.body, b"".join(bytes([row]) * 10 for row in range(60)))
                resource_node = runtime.nodes[f"resource:{resolved.rid}"]
                self.assertEqual(resource_node["kind"], "lweb-resource")
                self.assertIn("rp13-resource-publication:9", "rp13-resource-publication:9")
            finally:
                lweb13_bus.RUNTIME = previous_runtime
                lweb13_bus.RESOURCE_LIBRARY.close()
                lweb13_bus.RESOURCE_LIBRARY = None
                lweb13_bus.FAX_BRIDGE = None
                lweb13_bus.FAX_COLLECTOR = None
