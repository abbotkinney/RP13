import unittest

from chirp_data_codec import BROADCAST, KIND_RAW, ChirpDataFrame, encode
from chirp_data_runtime import FragmentAssembler, send_object


class FakeTransport:
    def __init__(self, max_packet_size):
        self.max_packet_size = max_packet_size
        self.packets = []

    def send_packet(self, packet):
        self.packets.append(bytes(packet))


class FragmentAssemblerTests(unittest.TestCase):
    def make_packet(self, index, count, payload, sequence=9, source=2, flags=0):
        return encode(ChirpDataFrame(
            KIND_RAW, flags, source, BROADCAST, sequence,
            index, count, payload,
        ))

    def test_reassembles_out_of_order(self):
        receiver = FragmentAssembler()
        self.assertIsNone(receiver.ingest(self.make_packet(2, 3, b"c")))
        self.assertIsNone(receiver.ingest(self.make_packet(0, 3, b"a")))
        self.assertEqual(receiver.ingest(self.make_packet(1, 3, b"b")), b"abc")
        self.assertEqual(receiver.inflight_count, 0)

    def test_identical_duplicate_is_idempotent(self):
        receiver = FragmentAssembler()
        first = self.make_packet(0, 2, b"a")
        self.assertIsNone(receiver.ingest(first))
        self.assertIsNone(receiver.ingest(first))
        self.assertEqual(receiver.ingest(self.make_packet(1, 2, b"b")), b"ab")

    def test_conflicting_duplicate_discards_assembly(self):
        receiver = FragmentAssembler()
        receiver.ingest(self.make_packet(0, 2, b"a"))
        with self.assertRaises(ValueError):
            receiver.ingest(self.make_packet(0, 2, b"x"))
        self.assertEqual(receiver.inflight_count, 0)

    def test_metadata_conflict_discards_assembly(self):
        receiver = FragmentAssembler()
        receiver.ingest(self.make_packet(0, 2, b"a"))
        with self.assertRaises(ValueError):
            receiver.ingest(self.make_packet(1, 3, b"b"))
        self.assertEqual(receiver.inflight_count, 0)

    def test_memory_and_inflight_limits(self):
        receiver = FragmentAssembler(max_object_bytes=3, max_inflight=1)
        receiver.ingest(self.make_packet(0, 2, b"aa", sequence=1))
        with self.assertRaises(BufferError):
            receiver.ingest(self.make_packet(0, 2, b"x", sequence=2))
        with self.assertRaises(ValueError):
            receiver.ingest(self.make_packet(1, 2, b"bb", sequence=1))
        self.assertEqual(receiver.inflight_count, 0)

    def test_expiry(self):
        now = [0.0]
        receiver = FragmentAssembler(ttl_seconds=5, clock=lambda: now[0])
        receiver.ingest(self.make_packet(0, 2, b"a"))
        now[0] = 5.0
        self.assertEqual(receiver.expire(), 1)
        self.assertEqual(receiver.inflight_count, 0)

    def test_single_packet_object(self):
        receiver = FragmentAssembler()
        self.assertEqual(receiver.ingest(self.make_packet(0, 1, b"whole")), b"whole")

    def test_sender_fragments_to_transport_budget(self):
        transport = FakeTransport(max_packet_size=16)  # 13-byte header + 3 data
        count = send_object(
            transport, b"abcdefgh", kind=KIND_RAW, source=7, sequence=12,
        )
        self.assertEqual(count, 3)
        self.assertTrue(all(len(p) <= 16 for p in transport.packets))
        receiver = FragmentAssembler()
        result = None
        for packet in reversed(transport.packets):
            completed = receiver.ingest(packet)
            if completed is not None:
                result = completed
        self.assertEqual(result, b"abcdefgh")

    def test_sender_rejects_transport_without_payload_capacity(self):
        transport = FakeTransport(max_packet_size=13)
        with self.assertRaises(ValueError):
            send_object(transport, b"x", kind=KIND_RAW, source=1, sequence=1)

    def test_sender_rejects_more_than_255_fragments(self):
        transport = FakeTransport(max_packet_size=14)
        with self.assertRaises(ValueError):
            send_object(transport, b"x" * 256, kind=KIND_RAW, source=1, sequence=1)


if __name__ == "__main__":
    unittest.main()
