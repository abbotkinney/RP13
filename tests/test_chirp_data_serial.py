import io
import unittest

from chirp_data_codec import BROADCAST, KIND_RAW
from chirp_data_runtime import FragmentAssembler, send_object
from chirp_data_serial import SerialPacketTransport


class SerialPacketTransportTests(unittest.TestCase):
    def test_packet_record_round_trip(self):
        stream = io.BytesIO()
        writer = SerialPacketTransport(stream, max_packet_size=64)
        writer.send_packet(b"abc")
        self.assertEqual(stream.getvalue(), b"\x00\x03abc")
        stream.seek(0)
        reader = SerialPacketTransport(stream, max_packet_size=64)
        self.assertEqual(reader.receive_packet(), b"abc")

    def test_fragmented_cdf_over_serial_records(self):
        stream = io.BytesIO()
        transport = SerialPacketTransport(stream, max_packet_size=20)
        original = b"USB CDC is a stream, CDF is packet framed."
        send_object(
            transport, original, kind=KIND_RAW, source=9,
            destination=BROADCAST, sequence=77,
        )
        stream.seek(0)
        receiver_transport = SerialPacketTransport(stream, max_packet_size=20)
        assembler = FragmentAssembler()
        result = None
        while stream.tell() < len(stream.getvalue()):
            completed = assembler.ingest(receiver_transport.receive_packet())
            if completed is not None:
                result = completed
        self.assertEqual(result, original)

    def test_rejects_zero_or_oversized_record_length(self):
        for raw in (b"\x00\x00", b"\x00\x05abcde"):
            reader = SerialPacketTransport(io.BytesIO(raw), max_packet_size=4)
            with self.assertRaises(ValueError):
                reader.receive_packet()

    def test_rejects_truncated_record(self):
        reader = SerialPacketTransport(io.BytesIO(b"\x00\x03ab"), max_packet_size=10)
        with self.assertRaises(EOFError):
            reader.receive_packet()


if __name__ == "__main__":
    unittest.main()
