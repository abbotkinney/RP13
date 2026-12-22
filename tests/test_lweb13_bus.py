import json
import tempfile
import unittest
from pathlib import Path
from argparse import Namespace

import rp13_codec as codec
import lweb13_bus


class LWebMNPIngressTests(unittest.TestCase):
    def test_bus_accepts_14_byte_packet_and_keeps_original_frame(self):
        base = codec.pack_hello(7, codec.CAP_WEB, 0, 1)
        packet = codec.append_mnp_bridge(base, verb=codec.MNP_PRESENCE, polarity=1, context=2)
        self.assertEqual(len(packet), 14)
        self.assertTrue(lweb13_bus.valid(packet))
        decoded = lweb13_bus.decode_packet(packet)
        self.assertEqual(decoded["node_id"], 7)
        self.assertEqual(decoded["mnp_bridge"], packet[13])
        self.assertEqual(decoded["base_frame"], base)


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
                    codec.append_mnp_bridge(
                        codec.pack_hello(sender, codec.CAP_FAX, runtime.rp13_engine.anchor_hash, 1),
                        verb=codec.MNP_PRESENCE,
                    ),
                    *[codec.append_mnp_bridge(
                        codec.pack_fax_delta(row, bytes([row]) * 10),
                        verb=codec.MNP_LOCAL,
                    ) for row in range(60)],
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
                self.assertIn(f"rp13-resource:9:{resolved.rid}", runtime.links)
            finally:
                lweb13_bus.RUNTIME = previous_runtime
                lweb13_bus.RESOURCE_LIBRARY.close()
                lweb13_bus.RESOURCE_LIBRARY = None
                lweb13_bus.FAX_BRIDGE = None
                lweb13_bus.FAX_COLLECTOR = None


class LWebReticulumTopologyTests(unittest.TestCase):
    def test_reticulum_peer_and_received_resource_enter_shared_topology(self):
        from types import SimpleNamespace

        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            anchors = root / "anchors.bin"
            anchors.write_bytes(codec.pack_anchor(339872400, -1184491600))
            runtime = lweb13_bus.create_runtime(Namespace(
                anchors=str(anchors), topology_config=None,
                resource_store=str(root / "resource-store"),
            ))
            old_runtime = lweb13_bus.RUNTIME
            old_adapter = getattr(lweb13_bus, "RETICULUM_ADAPTER", None)

            class FakeAdapter:
                identity = SimpleNamespace(hash=b"L" * 16)
                trusted_peers = {b"P" * 16: "peer-publisher"}

                @staticmethod
                def _peer_hash_for_link(_link):
                    return b"P" * 16

            try:
                lweb13_bus.RUNTIME = runtime
                lweb13_bus.RETICULUM_ADAPTER = FakeAdapter()
                peer_id = lweb13_bus.record_reticulum_peer(object())
                self.assertEqual(peer_id, "reticulum:" + (b"P" * 16).hex())
                self.assertEqual(runtime.nodes[peer_id]["availability"], "connected")
                self.assertTrue(any(
                    edge["kind"] == "reticulum-link"
                    for edge in runtime.links.values()
                ))

                manifest = runtime.resource_engine.publish_local(
                    name="lweb://system/peer/object.bin", body=b"peer-data",
                    revision=1, media_type="application/octet-stream",
                    issued_at=10, publisher="peer-publisher",
                )
                receipt = SimpleNamespace(
                    manifest=manifest, peer_identity_hash=b"P" * 16,
                    duplicate=False,
                )
                lweb13_bus.record_reticulum_resource(receipt)
                resource_id = "resource:" + manifest.rid
                self.assertIn(resource_id, runtime.nodes)
                self.assertTrue(any(
                    edge["kind"] == "reticulum-resource-transfer"
                    and edge["from"] == peer_id and edge["to"] == resource_id
                    for edge in runtime.links.values()
                ))
            finally:
                lweb13_bus.RUNTIME = old_runtime
                lweb13_bus.RETICULUM_ADAPTER = old_adapter
                lweb13_bus.RESOURCE_LIBRARY.close()
                lweb13_bus.RESOURCE_LIBRARY = None


class LWebCDFIngressTests(__import__("unittest").IsolatedAsyncioTestCase):
    async def test_fragmented_cdf_object_reassembles_into_persistent_resource(self):
        import asyncio
        import time
        import chirp_data_codec as cdf
        from chirp_data_runtime import send_object
        from argparse import Namespace

        class PacketSink:
            max_packet_size = 40

            def __init__(self):
                self.packets = []

            def send_packet(self, packet):
                self.packets.append(bytes(packet))

        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            anchors = root / "anchors.bin"
            anchors.write_bytes(codec.pack_anchor(339872400, -1184491600))
            runtime = lweb13_bus.create_runtime(Namespace(
                anchors=str(anchors), topology_config=None,
                resource_store=str(root / "resource-store"), cdf_node_id=1,
            ))
            old_runtime = lweb13_bus.RUNTIME
            lweb13_bus.RUNTIME = runtime
            try:
                payload = bytes(range(100))
                sink = PacketSink()
                count = send_object(
                    sink, payload, kind=cdf.KIND_OBJECT, source=17,
                    destination=1, sequence=3,
                )
                self.assertEqual(count, len(sink.packets))
                protocol = lweb13_bus.CDFProtocol()
                for packet in reversed(sink.packets):
                    protocol.datagram_received(packet, ("127.0.0.1", 9300))
                await asyncio.sleep(0)
                name = "lweb://system/objects/0011/0003"
                resolved = runtime.resource_engine.resolve(
                    name, now_s=int(time.time()) + 1,
                    policy=__import__("lweb_resource_engine").ResolvePolicy(
                        allow_unverified=True
                    ),
                )
                self.assertEqual(resolved.body, payload)
                source = runtime.nodes["cdf-source:17"]
                self.assertEqual(source["trust"], "transport-unverified")
                self.assertTrue(any(
                    edge["kind"] == "cdf-resource-publication"
                    for edge in runtime.links.values()
                ))
            finally:
                lweb13_bus.RUNTIME = old_runtime
                lweb13_bus.RESOURCE_LIBRARY.close()
                lweb13_bus.RESOURCE_LIBRARY = None
                lweb13_bus.CDF_BRIDGE = None
