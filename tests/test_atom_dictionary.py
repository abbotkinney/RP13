import unittest
import zlib
from atom_dictionary import AtomDictionary, ATOM_SENTINEL, HEADER, INDEX

class AtomDictionaryTests(unittest.TestCase):
    def setUp(self):
        self.dictionary, self.blob = AtomDictionary.compile(
            ["RAIN", "ING", "OVER", "VENICE", "BEACH", "TODAY"], version=1)

    def test_atoms_binary_header_index_pool_and_crc(self):
        self.assertEqual(self.blob[:4], b"RPAT")
        magic, version, reserved, count, checksum = HEADER.unpack(self.blob[:12])
        self.assertEqual((magic, version, reserved, count), (b"RPAT", 1, 0, 6))
        self.assertEqual(checksum, zlib.crc32(self.blob[12:]) & 0xffffffff)
        self.assertEqual(INDEX.unpack_from(self.blob, 12), (0, 4))
        self.assertEqual(AtomDictionary.from_bytes(self.blob).atoms, self.dictionary.atoms)

    def test_three_atom_sentinel_payload(self):
        payload = self.dictionary.encode_slot(["RAIN", "ING", "TODAY"])
        self.assertEqual(len(payload), 8)
        self.assertEqual(payload[0], ATOM_SENTINEL)
        self.assertEqual(payload.hex(), "ff01000100020006")
        self.assertEqual(self.dictionary.decode_slot(payload), "RAIN ING TODAY")

    def test_literal_utf8_remains_unchanged(self):
        payload = self.dictionary.encode_slot(["VENICE"])
        self.assertEqual(payload, b"VENICE\x00\x00")
        self.assertEqual(self.dictionary.decode_slot(payload), "VENICE")

    def test_unknown_phrase_falls_back_to_short_literal(self):
        payload = self.dictionary.encode_slot(["HI"])
        self.assertEqual(payload, b"HI\x00\x00\x00\x00\x00\x00")
        with self.assertRaises(ValueError):
            self.dictionary.encode_slot(["LONGER THAN EIGHT"])

    def test_version_mismatch_unknown_id_and_bad_padding_rejected(self):
        with self.assertRaisesRegex(ValueError, "version mismatch"):
            AtomDictionary.compile(["A"], 2)[0].decode_slot(bytes.fromhex("ff01000100000000"))
        with self.assertRaises(ValueError):
            self.dictionary.decode_slot(bytes.fromhex("ff01006300000000"))
        with self.assertRaises(ValueError):
            self.dictionary.decode_slot(bytes.fromhex("ff01000000010000"))

    def test_crc_truncation_and_trailing_data_rejected(self):
        with self.assertRaises(ValueError):
            AtomDictionary.from_bytes(self.blob[:-1])
        corrupted = bytearray(self.blob)
        corrupted[-1] ^= 1
        with self.assertRaisesRegex(ValueError, "CRC"):
            AtomDictionary.from_bytes(corrupted)
        with self.assertRaises(ValueError):
            AtomDictionary.from_bytes(self.blob + b"x")

if __name__ == "__main__":
    unittest.main()
