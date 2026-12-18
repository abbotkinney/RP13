import unittest

import audio_fsk_transport as fsk
import rp13_codec as codec
from lweb_map_runtime import LWebMapRuntime
from lweb_resource_engine import LWebResourceEngine, ResolvePolicy, ResolveStatus
from rp13_engine import UnifiedRP13Engine
from stateless_fax_bridge import (
    FaxTransfer,
    FaxTransferError,
    StatelessFaxResourceBridge,
    grayscale_image_to_600b,
    image_rows_to_600b,
)
from wefax_modem import WefaxImage


class StatelessFaxBridgeTests(unittest.TestCase):
    def setUp(self):
        self.anchors = codec.pack_anchor(340536910, -1182427660)
        self.live_engine = UnifiedRP13Engine(self.anchors)
        self.resources = LWebResourceEngine()
        self.resources.register_namespace("thermostat.la.local", allow_unsigned=True)
        self.runtime = LWebMapRuntime(self.live_engine, self.resources)
        self.bridge = StatelessFaxResourceBridge(
            self.runtime,
            namespace_authority="thermostat.la.local",
            publisher_id="hub-01",
        )
        self.image1 = bytearray(600)
        self.image1[20:30] = b"\xff" * 10

    def build(self, image, sender=42):
        return self.bridge.build_transfer(
            sender_node_id=sender,
            uptime_s=60,
            image_600b=bytes(image),
        )

    def test_complete_transfer_publishes_revision_one_and_does_not_mutate_live_peer(self):
        sent = []
        transfer = self.bridge.build_transfer(
            sender_node_id=42,
            uptime_s=60,
            image_600b=bytes(self.image1),
            transport_send_fn=sent.append,
        )
        self.assertEqual(len(sent), 61)
        self.assertTrue(all(len(frame) == 13 for frame in sent))
        self.assertEqual(transfer.complete_frame_count, 61)
        manifest = self.bridge.receive_and_publish(
            transfer=transfer,
            resource_path="living-room/display",
            now_ms=10_000,
        )
        self.assertEqual(manifest.revision, 1)
        self.assertEqual(manifest.cid, self.resources.cid_for(bytes(self.image1)))
        self.assertNotIn(42, self.live_engine.state.peers)
        self.assertNotIn(42, self.live_engine.state.fax)

    def test_second_independent_snapshot_increments_revision(self):
        transfer1 = self.build(self.image1)
        m1 = self.bridge.receive_and_publish(
            transfer=transfer1, resource_path="living-room/display", now_ms=10_000,
        )
        image2 = bytearray(self.image1)
        image2[30:40] = b"\xaa" * 10
        transfer2 = self.bridge.build_transfer(
            sender_node_id=42, uptime_s=120, image_600b=bytes(image2),
        )
        m2 = self.bridge.receive_and_publish(
            transfer=transfer2, resource_path="living-room/display", now_ms=20_000,
        )
        self.assertEqual((m1.revision, m2.revision), (1, 2))
        resolved = self.resources.resolve(
            "lweb://thermostat.la.local/living-room/display",
            now_s=20, policy=ResolvePolicy(allow_unverified=True),
        )
        self.assertEqual(resolved.status, ResolveStatus.FOUND_LOCAL_CURRENT)
        self.assertEqual(resolved.revision, 2)
        self.assertEqual(resolved.body, bytes(image2))

    def test_every_transfer_has_all_sixty_rows_from_zero_baseline(self):
        transfer = self.build(self.image1)
        rows = [codec.decode(frame)["row_y"] for frame in transfer.frames[1:]]
        self.assertEqual(rows, list(range(60)))
        # The wire masks are the framebuffer bytes themselves because baseline=0.
        self.assertEqual(transfer.frames[1][3:13], bytes(self.image1[0:10]))
        self.assertEqual(transfer.frames[3][3:13], bytes(self.image1[20:30]))

    def test_missing_row_rejected_without_publication(self):
        transfer = self.build(self.image1)
        incomplete = FaxTransfer(transfer.sender_node_id, transfer.frames[:-1])
        with self.assertRaises(FaxTransferError):
            self.bridge.receive_and_publish(
                transfer=incomplete, resource_path="living-room/display", now_ms=10_000,
            )
        self.assertEqual(self.resources.manifests, {})

    def test_duplicate_row_rejected_without_publication(self):
        transfer = self.build(self.image1)
        frames = list(transfer.frames)
        frames[-1] = frames[-2]
        duplicate = FaxTransfer(transfer.sender_node_id, tuple(frames))
        with self.assertRaises(FaxTransferError):
            self.bridge.receive_and_publish(
                transfer=duplicate, resource_path="living-room/display", now_ms=10_000,
            )
        self.assertEqual(self.resources.manifests, {})

    def test_anchor_hash_mismatch_rejected(self):
        transfer = self.build(self.image1)
        frames = list(transfer.frames)
        frames[0] = codec.pack_hello(
            node_id=42, caps_mask=codec.CAP_FAX,
            table_hash=0x12345678, uptime_s=60,
        )
        mismatched = FaxTransfer(transfer.sender_node_id, tuple(frames))
        with self.assertRaisesRegex(FaxTransferError, "anchor hash"):
            self.bridge.receive_and_publish(
                transfer=mismatched, resource_path="living-room/display", now_ms=10_000,
            )
        self.assertEqual(self.resources.manifests, {})

    def test_audio_fsk_transport_round_trip_preserves_canonical_frame(self):
        transfer = self.build(self.image1)
        for frame in (transfer.frames[0], transfer.frames[1], transfer.frames[-1]):
            self.assertEqual(fsk.demodulate_pcm(fsk.modulate_pcm(frame)), frame)

    def test_image_normalizer_packs_white_pixels_msb_first(self):
        rows = [[0] * 80 for _ in range(60)]
        rows[0][0] = 1
        rows[0][7] = 1
        packed = image_rows_to_600b(rows)
        self.assertEqual(packed[0], 0x81)
        self.assertEqual(len(packed), 600)

    def test_grayscale_image_resizes_to_canonical_framebuffer(self):
        image = WefaxImage(160, 120, 288, 120, 8000, bytes([0] * (160 * 120)))
        self.assertEqual(grayscale_image_to_600b(image), bytes(600))
        white = WefaxImage(160, 120, 288, 120, 8000, bytes([255] * (160 * 120)))
        self.assertEqual(grayscale_image_to_600b(white), bytes([255]) * 600)

    def test_bad_image_and_binary_grid_rejected(self):
        with self.assertRaises(ValueError):
            image_rows_to_600b([[2] * 80 for _ in range(60)])
        with self.assertRaises(ValueError):
            grayscale_image_to_600b(WefaxImage(10, 10, 288, 120, 8000, b"bad"))


if __name__ == "__main__":
    unittest.main(verbosity=2)


class FaxTransferCollectorTests(unittest.TestCase):
    def setUp(self):
        from stateless_fax_bridge import FaxTransferCollector
        self.collector = FaxTransferCollector()
        self.hello = codec.pack_hello(42, codec.CAP_FAX, 0x12345678, 10)

    def test_collects_complete_source_attributed_snapshot_in_row_order(self):
        from stateless_fax_bridge import FaxTransferCollector
        collector = FaxTransferCollector()
        collector.ingest_frame(self.hello, source_node_id=42, now_ms=1000)
        transfer = None
        for row in reversed(range(60)):
            transfer = collector.ingest_frame(
                codec.pack_fax_delta(row, bytes([row & 0xFF]) * 10),
                source_node_id=42,
                now_ms=1000 + row,
            ) or transfer
        self.assertIsNotNone(transfer)
        self.assertEqual(transfer.sender_node_id, 42)
        self.assertEqual(len(transfer.frames), 61)
        self.assertEqual(
            [codec.decode(frame)["row_y"] for frame in transfer.frames[1:]],
            list(range(60)),
        )
        self.assertEqual(collector.inflight_count, 0)

    def test_rejects_link_source_mismatch_and_duplicate_rows(self):
        from stateless_fax_bridge import FaxTransferCollector, FaxTransferError
        collector = FaxTransferCollector()
        with self.assertRaises(FaxTransferError):
            collector.ingest_frame(self.hello, source_node_id=43, now_ms=1)
        collector.ingest_frame(self.hello, source_node_id=42, now_ms=1)
        row = codec.pack_fax_delta(0, bytes(10))
        collector.ingest_frame(row, source_node_id=42, now_ms=2)
        with self.assertRaises(FaxTransferError):
            collector.ingest_frame(row, source_node_id=42, now_ms=3)
        self.assertEqual(collector.inflight_count, 0)

    def test_incomplete_transfers_expire_without_becoming_resources(self):
        from stateless_fax_bridge import FaxTransferCollector
        collector = FaxTransferCollector(ttl_ms=10)
        collector.ingest_frame(self.hello, source_node_id=42, now_ms=100)
        self.assertEqual(collector.expire(109), 0)
        self.assertEqual(collector.expire(110), 1)
        self.assertEqual(collector.inflight_count, 0)
