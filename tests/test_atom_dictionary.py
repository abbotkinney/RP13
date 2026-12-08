import tempfile
import unittest
from pathlib import Path

from atom_dictionary import AtomDictionary, SLOT_ATOM_SEQ_U16X4, decode_slot_value


class AtomDictionaryTests(unittest.TestCase):
    def setUp(self):
        self.dictionary = AtomDictionary.from_mapping({
            1: "RAIN", 2: "ING", 3: "OVER", 4: "VENICE",
            5: "BEACH", 6: "TODAY"
        })

    def test_four_u16_references_fill_exactly_eight_bytes(self):
        payload = self.dictionary.encode_refs([1, 2, 3, 6])
        self.assertEqual(len(payload), 8)
        self.assertEqual(payload.hex(), "0001000200030006")
        self.assertEqual(self.dictionary.decode_refs(payload), "RAININGOVERTODAY")

    def test_padding_and_local_template_slot_decoder(self):
        payload = self.dictionary.encode_refs([4, 5])
        self.assertEqual(self.dictionary.decode_refs(payload), "VENICEBEACH")
        self.assertEqual(
            decode_slot_value(payload, SLOT_ATOM_SEQ_U16X4, self.dictionary),
            "VENICEBEACH"
        )

    def test_binary_round_trip_and_digest_stability(self):
        restored = AtomDictionary.from_bytes(self.dictionary.to_bytes())
        self.assertEqual(restored.atoms, self.dictionary.atoms)
        self.assertEqual(restored.digest, self.dictionary.digest)

    def test_rejects_unknown_and_noncanonical_ids(self):
        with self.assertRaises(ValueError):
            self.dictionary.encode_refs([999])
        with self.assertRaises(ValueError):
            self.dictionary.decode_refs(bytes.fromhex("0001000000020000"))

    def test_rejects_trailing_or_truncated_binary_data(self):
        with self.assertRaises(ValueError):
            AtomDictionary.from_bytes(self.dictionary.to_bytes() + b"x")
        with self.assertRaises(ValueError):
            AtomDictionary.from_bytes(self.dictionary.to_bytes()[:-1])


if __ __name__ == "__main__":
    unittest.main()
