import unittest

from lora_link_runtime import ReliableLoRaSerialEndpoint
from rp13_codec import pack_hello


class MemoryDuplex:
    def __init__(self):
        self.incoming = bytearray()
        self.peer = None

    def read(self, count=-1):
        if count < 0:
            count = len(self.incoming)
        count = min(count, len(self.incoming))
        value = bytes(self.incoming[:count])
        del self.incoming[:count]
        return value

    def write(self, data):
        self.peer.incoming.extend(bytes(data))
        return len(data)

    def flush(self):
        pass


def duplex_pair():
    left, right = MemoryDuplex(), MemoryDuplex()
    left.peer, right.peer = right, left
    return left, right


class ReliableLoRaSerialTests(unittest.TestCase):
    def test_serial_framing_data_delivery_and_ack_clear_pending(self):
        a_stream, b_stream = duplex_pair()
        a = ReliableLoRaSerialEndpoint(a_stream, 7, clock=lambda: 10.0)
        b = ReliableLoRaSerialEndpoint(b_stream, 8, clock=lambda: 10.0)
        frame = pack_hello(7, 15, 0x12345678, 1)

        sequence = a.send_frame(8, frame)
        self.assertEqual(sequence, 0)
        self.assertEqual(bytes(b_stream.incoming[:2]), b"\x00\x1a")
        received = b.receive_frame()
        self.assertEqual((received.source, received.destination, received.sequence), (7, 8, 0))
        self.assertEqual(received.frame, frame)
        self.assertEqual(a.receive_frame(), None)
        self.assertEqual(a.pending, ())

    def test_duplicate_data_is_reacked_but_not_delivered_twice(self):
        a_stream, b_stream = duplex_pair()
        a = ReliableLoRaSerialEndpoint(a_stream, 7)
        b = ReliableLoRaSerialEndpoint(b_stream, 8)
        a.send_frame(8, pack_hello(7, 15, 1, 1))
        first_record = bytes(b_stream.incoming)
        self.assertIsNotNone(b.receive_frame())

        b_stream.incoming.extend(first_record)
        self.assertIsNone(b.receive_frame())
        # Both the original and duplicate receive an ACK.
        self.assertTrue(a_stream.incoming)

    def test_retry_resends_identical_packet_and_expires_after_limit(self):
        now = [100.0]
        a_stream, b_stream = duplex_pair()
        a = ReliableLoRaSerialEndpoint(
            a_stream, 7, retry_interval_s=2, max_retries=1,
            clock=lambda: now[0],
        )
        frame = pack_hello(7, 15, 1, 1)
        a.send_frame(8, frame)
        first_record = bytes(b_stream.incoming)

        now[0] = 103.0
        result = a.retry_due()
        self.assertEqual(result.retransmitted, 1)
        self.assertEqual(result.expired, ())
        second_record = bytes(b_stream.incoming)[len(first_record):]
        self.assertEqual(second_record, first_record)

        now[0] = 106.0
        result = a.retry_due()
        self.assertEqual(result.retransmitted, 0)
        self.assertEqual(result.expired, ((8, 0),))
        self.assertEqual(a.pending, ())

    def test_ack_from_wrong_peer_cannot_clear_pending_packet(self):
        a_stream, b_stream = duplex_pair()
        a = ReliableLoRaSerialEndpoint(a_stream, 7)
        a.send_frame(8, pack_hello(7, 15, 1, 1))
        from lora_link import encode_ack
        wrong_ack = encode_ack(9, 7, 0)
        from chirp_data_serial import SerialPacketTransport
        SerialPacketTransport(b_stream).send_packet(wrong_ack)
        self.assertIsNone(a.receive_frame())
        self.assertEqual(a.pending, ((8, 0),))


if __name__ == "__main__":
    unittest.main()
