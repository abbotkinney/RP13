import socket
import unittest

from chirp_data_codec import BROADCAST, KIND_RAW
from chirp_data_runtime import FragmentAssembler, send_object
from chirp_data_udp import UDPReceiver, UDPTransport


class UDPAdapterTests(unittest.TestCase):
    def test_udp_datagrams_carry_cdf_and_reassemble(self):
        with UDPReceiver(max_packet_size=20) as receiver:
            with UDPTransport(receiver.address, max_packet_size=20) as transport:
                source = b"packet transport without a handshake"
                count = send_object(
                    transport, source, kind=KIND_RAW, source=5,
                    destination=BROADCAST, sequence=100,
                )
                self.assertGreater(count, 1)
                assembler = FragmentAssembler()
                result = None
                for _ in range(count):
                    packet = receiver.receive_packet(timeout=1.0)
                    complete = assembler.ingest(packet)
                    if complete is not None:
                        result = complete
                self.assertEqual(result, source)

    def test_udp_adapter_rejects_oversized_send(self):
        with UDPReceiver(max_packet_size=20) as receiver:
            with UDPTransport(receiver.address, max_packet_size=20) as transport:
                with self.assertRaises(ValueError):
                    transport.send_packet(b"x" * 21)

    def test_receiver_rejects_oversized_datagram(self):
        with UDPReceiver(max_packet_size=20) as receiver:
            sender = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            try:
                sender.sendto(b"x" * 21, receiver.address)
                with self.assertRaises(ValueError):
                    receiver.receive_packet(timeout=1.0)
            finally:
                sender.close()


if __name__ == "__main__":
    unittest.main()
