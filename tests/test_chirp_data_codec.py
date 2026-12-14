import unittest

from chirp_data_codec import (
    ANONYMOUS, BROADCAST, FLAG_RECEIPT_REQUESTED, HEADER_SIZE,
    KIND_RAW, ChirpDataFrame, decode, encode,
)


class ChirpDataCodecTests(unittest.TestCase):
    def test_golden_broadcast_raw_packet(self):
        frame = ChirpDataFrame(
            KIND_RAW, 0, 7, BROADCAST, 42, 0, 1,
            bytes.fromhex("DE AD BE EF"),
        )
        expected = bytes.fromhex(
            "C7 01 01 00 00 07 FF FF 00 2A 00 01 04 DE AD BE EF"
        )
        self.assertEqual(encode(frame), expected)
        self.assertEqual(decode(expected), frame)

    def test_anonymous_sender_and_receipt_flag(self):
        frame = ChirpDataFrame(
            KIND_RAW, FLAG_RECEIPT_REQUESTED, ANONYMOUS, BROADCAST,
            1, 0, 1, b"x",
        )
        self.assertEqual(decode(encode(frame)), frame)
        self.assertTrue(decode(encode(frame)).receipt_requested)

    def test_fragment_metadata_round_trips(self):
        frame = ChirpDataFrame(KIND_RAW, 0, 3, BROADCAST, 99, 1, 3, b"part")
        self.assertEqual(decode(encode(frame)), frame)

    def test_unknown_kind_is_preserved(self):
        frame = ChirpDataFrame(0xE2, 0, 1, BROADCAST, 5, 0, 1, b"opaque")
        self.assertEqual(decode(encode(frame)), frame)

    def test_rejects_wrong_lengths(self):
        packet = encode(ChirpDataFrame(KIND_RAW, 0, 1, BROADCAST, 1, 0, 1, b"x"))
        with self.assertRaises(ValueError):
            decode(packet[:-1])
        with self.assertRaises(ValueError):
            decode(packet + b"extra")
        with self.assertRaises(ValueError):
            decode(packet[:HEADER_SIZE - 1])

    def test_rejects_invalid_magic_version_flags_and_kind(self):
        packet = bytearray(encode(ChirpDataFrame(KIND_RAW, 0, 1, BROADCAST, 1, 0, 1, b"x")))
        for offset, value in ((0, 0), (1, 2), (3, 0x80), (2, 0)):
            damaged = packet.copy()
            damaged[offset] = value
            with self.assertRaises(ValueError):
                decode(damaged)

    def test_rejects_bad_fragment_ranges(self):
        packet = bytearray(encode(ChirpDataFrame(KIND_RAW, 0, 1, BROADCAST, 1, 0, 1, b"x")))
        packet[10] = 1
        with self.assertRaises(ValueError):
            decode(packet)
        packet[10] = 0
        packet[11] = 0
        with self.assertRaises(ValueError):
            decode(packet)

    def test_rejects_empty_payload(self):
        with self.assertRaises(ValueError):
            encode(ChirpDataFrame(KIND_RAW, 0, 1, BROADCAST, 1, 0, 1, b""))


if __name__ == "__main__":
    unittest.main()
