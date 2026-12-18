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


if __name__ == "__main__":
    unittest.main()
