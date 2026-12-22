import unittest

from lora_link import (
    ACK, DATA, PeerLink, decode, encode_ack, encode_data
)
from rp13_codec import MNP_PRESENCE, append_mnp_bridge, pack_hello


class LoRaLinkTests(unittest.TestCase):
    def test_data_preserves_rp13_frame_and_endpoint_metadata(self):
        frame = pack_hello(7, 15, 0x12345678, 1)
        raw = encode_data(7, 8, 42, frame)
        packet = decode(raw)
        self.assertEqual((packet.kind, packet.source, packet.destination, packet.sequence), (DATA, 7, 8, 42))
        self.assertEqual(packet.payload, frame)


    def test_data_preserves_14_byte_rp13_mnp_packet(self):
        base = pack_hello(7, 15, 0x12345678, 1)
        frame = append_mnp_bridge(base, verb=MNP_PRESENCE, polarity=1, context=2)
        raw = encode_data(7, 8, 43, frame)
        packet = decode(raw)
        self.assertEqual(len(packet.payload), 14)
        self.assertEqual(packet.payload, frame)
        self.assertEqual(packet.payload[:13], base)

    def test_ack_is_explicit_and_matches_sequence(self):
        packet = decode(encode_ack(8, 7, 42))
        self.assertEqual((packet.kind, packet.source, packet.destination, packet.sequence), (ACK, 8, 7, 42))

    def test_crc_corruption_is_rejected(self):
        raw = bytearray(encode_data(7, 8, 1, pack_hello(7, 15, 1, 1)))
        raw[12] ^= 1
        with self.assertRaisesRegex(ValueError, "CRC"):
            decode(bytes(raw))

    def test_peer_suppresses_duplicate_delivery_but_reacks(self):
        sender = PeerLink(7)
        receiver = PeerLink(8)
        raw = sender.send(8, pack_hello(7, 15, 1, 1))
        packet, ack, delivered = receiver.receive(raw)
        self.assertTrue(delivered)
        self.assertEqual(decode(ack).sequence, packet.sequence)
        packet2, ack2, delivered2 = receiver.receive(raw)
        self.assertFalse(delivered2)
        self.assertEqual(ack2, ack)

    def test_wrong_destination_is_rejected(self):
        raw = encode_data(7, 9, 1, pack_hello(7, 15, 1, 1))
        with self.assertRaisesRegex(ValueError, "another node"):
            PeerLink(8).receive(raw)

    def test_broadcast_has_no_ack(self):
        raw = PeerLink(7).send(0xFFFF, pack_hello(7, 15, 1, 1))
        _, ack, delivered = PeerLink(8).receive(raw)
        self.assertTrue(delivered)
        self.assertIsNone(ack)


if __name__ == "__main__":
    unittest.main()
