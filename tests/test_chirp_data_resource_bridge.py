import unittest

import chirp_data_codec as cdf
from chirp_data_runtime import send_object
from chirp_data_resource_bridge import CDFResourceBridge
from lweb_resource_engine import LWebResourceEngine


class MemoryTransport:
    def __init__(self, max_packet_size=25):
        self.max_packet_size = max_packet_size
        self.packets = []

    def send_packet(self, packet):
        self.packets.append(bytes(packet))


class CDFResourceBridgeTests(unittest.TestCase):
    def setUp(self):
        self.resources = LWebResourceEngine(max_resource_bytes=4096)
        self.resources.register_namespace("radio.example", allow_unsigned=True)
        self.bridge = CDFResourceBridge(
            self.resources,
            namespace_authority="radio.example",
            publisher_id="local-ingress",
            local_node_id=0x2222,
        )

    def test_fragmented_object_publishes_only_after_complete_reassembly(self):
        payload = bytes(range(180))
        tx = MemoryTransport()
        count = send_object(
            tx, payload, kind=cdf.KIND_OBJECT, source=0x1234,
            destination=0x2222, sequence=7,
        )
        self.assertEqual(count, len(tx.packets))
        self.assertGreater(count, 1)

        for packet in tx.packets[:-1]:
            self.assertIsNone(self.bridge.ingest(packet, now_s=1000))
        self.assertEqual(self.resources.objects, {})

        receipt = self.bridge.ingest(tx.packets[-1], now_s=1001)
        self.assertIsNotNone(receipt)
        self.assertEqual(receipt.source_id, 0x1234)
        self.assertEqual(receipt.destination_id, 0x2222)
        self.assertEqual(receipt.sequence, 7)
        self.assertEqual(receipt.verification, "transport-unverified")
        self.assertEqual(receipt.manifest.canonical_name,
                         "lweb://radio.example/objects/1234/0007")
        self.assertEqual(self.resources.objects[receipt.manifest.cid], payload)
        self.assertEqual(receipt.manifest.size, len(payload))

    def test_out_of_order_fragments_are_reassembled(self):
        payload = b"LWeb resource object" * 8
        tx = MemoryTransport()
        send_object(tx, payload, kind=cdf.KIND_OBJECT, source=0x1010,
                    destination=0x2222, sequence=9)
        receipt = None
        for packet in reversed(tx.packets):
            result = self.bridge.ingest(packet, now_s=2000)
            if result is not None:
                receipt = result
        self.assertIsNotNone(receipt)
        self.assertEqual(self.resources.objects[receipt.manifest.cid], payload)

    def test_same_object_name_uses_monotonic_resource_revisions(self):
        for version in (b"first", b"second"):
            tx = MemoryTransport(max_packet_size=64)
            send_object(tx, version, kind=cdf.KIND_OBJECT, source=0x1234,
                        destination=0x2222, sequence=11)
            receipt = self.bridge.ingest(tx.packets[0], now_s=3000)
            self.assertIsNotNone(receipt)
            self.assertEqual(receipt.manifest.revision, 1 if version == b"first" else 2)

    def test_non_object_and_anonymous_packets_are_rejected(self):
        raw = cdf.encode(cdf.ChirpDataFrame(
            kind=cdf.KIND_RAW, flags=0, source=1, destination=0x2222,
            sequence=1, fragment_index=0, fragment_count=1, payload=b"x",
        ))
        with self.assertRaisesRegex(ValueError, "KIND_OBJECT"):
            self.bridge.ingest(raw, now_s=1)

        anonymous = cdf.encode(cdf.ChirpDataFrame(
            kind=cdf.KIND_OBJECT, flags=0, source=cdf.ANONYMOUS,
            destination=0x2222, sequence=2, fragment_index=0,
            fragment_count=1, payload=b"x",
        ))
        with self.assertRaisesRegex(ValueError, "anonymous"):
            self.bridge.ingest(anonymous, now_s=1)

    def test_destination_mismatch_is_rejected(self):
        packet = cdf.encode(cdf.ChirpDataFrame(
            kind=cdf.KIND_OBJECT, flags=0, source=1, destination=0x3333,
            sequence=1, fragment_index=0, fragment_count=1, payload=b"x",
        ))
        with self.assertRaisesRegex(ValueError, "different receiver"):
            self.bridge.ingest(packet, now_s=1)


if __name__ == "__main__":
    unittest.main()
