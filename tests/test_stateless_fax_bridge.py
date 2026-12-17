import hashlib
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
        self.baseline = bytes(600)
        self.image1 = bytearray(600)
        self.image1[20:30] = b"\xff" * 10

    def build(self, image, baseline=None, sender=42):
        return self.bridge.build_transfer(
            sender_node_id=sender,
            uptime_s=60,
            baseline_600b=self.baseline if baseline is None else baseline,
            image_600b=bytes(image),
        )

    def test_complete_transfer_publishes_revision_one_and_does_not_mutate_live_peer(self):
        sent = []
        transfer = self.bridge.build_transfer(
            sender_node_id=42,
            uptime_s=60,
            baseline_600b=self.baseline,
            image_600b=bytes(self.image1),
            transport_send_fn=sent.append,
        )
        self.assertEqual(len(sent), 61)
        self.assertTrue(all(len(frame) == 13 for frame in sent))
        self.assertEqual(transfer.complete_frame_count, 61)
        manifest = self.bridge.receive_and_publish(
            transfer=transfer,
            baseline_600b=self.baseline,
            resource_path="living-room/display",
            now_ms=10_000,
        )
        self.assertEqual(manifest.revision, 1)
        self.assertEqual(manifest.cid, self.resources.cid_for(bytes(self.image1)))
        self.assertNotIn(42, self.live_engine.state.peers)
        self.assertNotIn(42, self.live_engine.state.fax)

    def test_second_snapshot_increments_revision(self):
        transfer1 = self.build(self.image1)
        m1 = self.bridge.receive_and_publish(
            transfer=transfer1, baseline_600b=self.baseline,
            resource_path="living-room/display", now_ms=10_000,
        )
        image2 = bytearray(self.image1)
        image2[30:40] = b"\xaa" * 10
        transfer2 = self.bridge.build_transfer(
            sender_node_id=42, uptime_s=120,
            baseline_600b=bytes(self.image1), image_600b=bytes(image2),
        )
        m2 = self.bridge.receive_and_publish(
            transfer=transfer2, baseline_600b=bytes(self.image1),
            resource_path="living-room/display", now_ms=20_000,
        )
        self.assertEqual((m1.revision, m2.revision), (1, 2))
        resolved = self.resources.resolve(
            "lweb://thermostat.la.local/living-room/display",
            now_s=20, policy=ResolvePolicy(allow_unverified=True),
        )
        self.assertEqual(resolved.status, ResolveStatus.FOUND_LOCAL_CURRENT)
        self.assertEqual(resolved.revision, 2)
        self.assertEqual(resolved.body, bytes(image2))

    def test_missing_row_rejected_without_publication(self):
        transfer = self.build(self.image1)
        incomplete = FaxTransfer(
            transfer.sender_node_id, transfer.baseline_sha256,
            transfer.target_sha256, transfer.frames[:-1],
        )
        with self.assertRaises(FaxTransferError):
            self.bridge.receive_and_publish(
                transfer=incomplete, baseline_600b=self.baseline,
                resource_path="living-room/display", now_ms=10_000,
            )
        self.assertEqual(self.resources.manifests, {})

    def test_duplicate_row_rejected_without_publication(self):
        transfer = self.build(self.image1)
        frames = list(transfer.frames)
        frames[-1] = frames[-2]
        duplicate = FaxTransfer(
            transfer.sender_node_id, transfer.baseline_sha256,
            transfer.target_sha256, tuple(frames),
        )
        with self.assertRaises(FaxTransferError):
            self.bridge.receive_and_publish(
                transfer=duplicate, baseline_600b=self.baseline,
                resource_path="living-room/display", now_ms=10_000,
            )
        self.assertEqual(self.resources.manifests, {})

    def test_wrong_baseline_rejected(self):
        transfer = self.build(self.image1)
        with self.assertRaisesRegex(FaxTransferError, "baseline digest"):
            self.bridge.receive_and_publish(
                transfer=transfer, baseline_600b=bytes([1]) * 600,
                resource_path="living-room/display", now_ms=10_000,
            )

    def test_target_digest_mismatch_rejected(self):
        transfer = self.build(self.image1)
        corrupted = FaxTransfer(
            transfer.sender_node_id, transfer.baseline_sha256,
            hashlib.sha256(bytes(600)).hexdigest(), transfer.frames,
        )
        with self.assertRaisesRegex(FaxTransferError, "target digest"):
            self.bridge.receive_and_publish(
                transfer=corrupted, baseline_600b=self.baseline,
                resource_path="living-room/display", now_ms=10_000,
            )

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
        packed = grayscale_image_to_600b(image)
        self.assertEqual(packed, bytes(600))
        white = WefaxImage(160, 120, 288, 120, 8000, bytes([255] * (160 * 120)))
        self.assertEqual(grayscale_image_to_600b(white), bytes([255]) * 600)

    def test_bad_image_and_binary_grid_rejected(self):
        with self.assertRaises(ValueError):
            image_rows_to_600b([[2] * 80 for _ in range(60)])
        with self.assertRaises(ValueError):
            grayscale_image_to_600b(WefaxImage(10, 10, 288, 120, 8000, b"bad"))


if __name__ == "__main__":
    unittest.main(verbosity=2)
