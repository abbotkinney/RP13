import unittest

from lora_link import decode
from lora_link_gateway import LoRaLinkGateway
from rp13_codec import pack_hello


class FakeDatagramTransport:
    def __init__(self):
        self.sent = []

    def sendto(self, data, address):
        self.sent.append((bytes(data), address))


class LoRaLinkGatewayTests(unittest.TestCase):
    def test_bidirectional_data_ack_and_source_attribution(self):
        now = [10.0]
        delivered_a, delivered_b = [], []
        a = LoRaLinkGateway(7, lambda frame, source, addr: delivered_a.append((frame, source, addr)),
                            clock=lambda: now[0])
        b = LoRaLinkGateway(8, lambda frame, source, addr: delivered_b.append((frame, source, addr)),
                            clock=lambda: now[0])
        a.transport = FakeDatagramTransport()
        b.transport = FakeDatagramTransport()
        addr_a, addr_b = ("127.0.0.1", 10007), ("127.0.0.1", 10008)
        frame = pack_hello(7, 15, 0x12345678, 1)

        a.send_frame(8, frame, address=addr_b)
        packet, sent_addr = a.transport.sent[-1]
        self.assertEqual(sent_addr, addr_b)
        b.datagram_received(packet, addr_a)
        self.assertEqual(delivered_b, [(frame, 7, addr_a)])
        ack, ack_addr = b.transport.sent[-1]
        self.assertEqual(decode(ack).kind, 2)
        self.assertEqual(ack_addr, addr_a)
        a.datagram_received(ack, addr_b)
        self.assertEqual(a.link.pending_packets(), ())

    def test_duplicate_is_acked_but_only_delivered_once(self):
        delivered = []
        a = LoRaLinkGateway(7, lambda *args: None)
        b = LoRaLinkGateway(8, lambda *args: delivered.append(args))
        a.transport = FakeDatagramTransport()
        b.transport = FakeDatagramTransport()
        raw = a.link.send(8, pack_hello(7, 15, 1, 1))
        addr = ("127.0.0.1", 7000)
        b.datagram_received(raw, addr)
        b.datagram_received(raw, addr)
        self.assertEqual(len(delivered), 1)
        self.assertEqual(len(b.transport.sent), 2)
        self.assertTrue(all(decode(item[0]).kind == 2 for item in b.transport.sent))

    def test_queued_frames_wait_for_each_matching_ack(self):
        delivered = []
        a = LoRaLinkGateway(7, lambda *args: None)
        b = LoRaLinkGateway(8, lambda frame, source, addr: delivered.append(frame))
        a.transport = FakeDatagramTransport()
        b.transport = FakeDatagramTransport()
        addr_a, addr_b = ("127.0.0.1", 17007), ("127.0.0.1", 17008)
        frames = [pack_hello(7, 15, 1, n) for n in (1, 2, 3)]

        self.assertEqual(a.queue_frame(8, frames[0], address=addr_b), 1)
        self.assertEqual(a.queue_frame(8, frames[1]), 2)
        self.assertEqual(a.queue_frame(8, frames[2]), 3)
        self.assertEqual(len(a.transport.sent), 1)

        for index in range(3):
            raw, target = a.transport.sent[index]
            self.assertEqual(target, addr_b)
            packet = decode(raw)
            self.assertEqual(packet.sequence, index)
            b.datagram_received(raw, addr_a)
            self.assertEqual(delivered, frames[:index + 1])
            ack, ack_target = b.transport.sent[-1]
            self.assertEqual(ack_target, addr_a)
            a.datagram_received(ack, addr_b)
            self.assertEqual(len(a.transport.sent), min(index + 2, 3))

        self.assertEqual(a.link.pending_packets(), ())
        self.assertEqual(a.queue_depth(8), 0)

    def test_queue_is_bounded(self):
        gateway = LoRaLinkGateway(7, lambda *args: None, max_queued_frames=1)
        gateway.transport = FakeDatagramTransport()
        addr = ("127.0.0.1", 18008)
        gateway.queue_frame(8, pack_hello(7, 15, 1, 1), address=addr)
        gateway.queue_frame(8, pack_hello(7, 15, 1, 2))
        with self.assertRaises(BufferError):
            gateway.queue_frame(8, pack_hello(7, 15, 1, 3))

    def test_retry_reuses_exact_envelope_and_times_out(self):
        now = [0.0]
        gateway = LoRaLinkGateway(7, lambda *args: None, retry_interval_s=2,
                                  max_retries=1, clock=lambda: now[0])
        gateway.transport = FakeDatagramTransport()
        addr = ("127.0.0.1", 8000)
        gateway.send_frame(8, pack_hello(7, 15, 1, 1), address=addr)
        original = gateway.transport.sent[0][0]
        now[0] = 3
        self.assertEqual(gateway.retry_due(), (1, ()))
        self.assertEqual(gateway.transport.sent[1][0], original)
        now[0] = 6
        self.assertEqual(gateway.retry_due(), (0, ((8, 0),)))


if __name__ == "__main__":
    unittest.main()
