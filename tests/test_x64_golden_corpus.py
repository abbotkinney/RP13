"""Exercise the shared x64 corpus against the existing RP-13 atom runtime.

The x256 vectors are intentionally not executed here: x256 is an RP-13E
experimental envelope and is not part of the RP-13 v1 runtime.
"""
import json
import unittest
from pathlib import Path

from atom_dictionary import AtomDictionary, PrereqMismatchError

ROOT = Path(__file__).resolve().parents[1]
CORPUS = json.loads((ROOT / "golden_vectors_x64_x256.json").read_text(encoding="utf-8"))
FIX = CORPUS["canonical_fixtures"]


class X64GoldenCorpusTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.dictionary, _ = AtomDictionary.compile(
            [item["text"] for item in FIX["atom_dictionary"]], version=2
        )

    def vector(self, vector_id):
        return next(v for v in CORPUS["x64"]["vectors"] if v["id"] == vector_id)

    def payload(self, vector):
        frame = bytes.fromhex(vector["frame_hex"])
        self.assertEqual(len(frame), 13)
        return frame[5:13]

    def test_fixture_crc_and_atom_dictionary(self):
        import zlib
        body = bytes.fromhex(FIX["rpat_body_hex"])
        self.assertEqual(len(body), FIX["rpat_body_length_octets"])
        self.assertEqual(f"{zlib.crc32(body) & 0xffffffff:08x}", FIX["dict_crc32_hex"])
        self.assertEqual(self.dictionary.atoms, {
            1: "CLEAR_SKY", 2: "MARINE_FOG", 3: "SURF_4_6_FT",
            4: "GATEWAY_ONLINE", 5: "TRAFFIC_HEAVY",
        })

    def test_variant_zero_decodes_exact_atom_ids(self):
        v = self.vector("x64-variant0-valid")
        variant, tokens = self.dictionary.decode_bundle_64x(self.payload(v))
        self.assertEqual(variant, v["expected_variant"])
        self.assertEqual(tokens, ["MARINE_FOG", "SURF_4_6_FT", "GATEWAY_ONLINE"])

    def test_variant_one_accepts_zero_tail_and_decodes_two_atoms(self):
        v = self.vector("x64-variant1-valid-zero-tail")
        variant, tokens = self.dictionary.decode_bundle_64x(self.payload(v))
        self.assertEqual(variant, v["expected_variant"])
        self.assertEqual(tokens, ["TRAFFIC_HEAVY", "CLEAR_SKY"])

    def test_interior_zero_padding_is_rejected(self):
        v = self.vector("x64-interior-zero-padding-invalid")
        with self.assertRaises(PrereqMismatchError):
            self.dictionary.decode_bundle_64x(self.payload(v))

    def test_unknown_atom_is_rejected(self):
        v = self.vector("x64-unknown-atom-invalid")
        with self.assertRaises(PrereqMismatchError):
            self.dictionary.decode_bundle_64x(self.payload(v))

    def test_unregistered_expansion_target_rolls_back_all_slots(self):
        v = self.vector("x64-unregistered-target-slot-invalid")
        slots = {1: "keep-1", 2: "keep-2", 3: "keep-3"}
        before = dict(slots)
        def expand(_variant, tokens):
            return {1: "HEADER", 2: tokens[0], 3: tokens[1], 4: tokens[2]}
        with self.assertRaises(PrereqMismatchError):
            self.dictionary.apply_bundle_64x_atomic(
                self.payload(v), slots, v["allowed_slots"], expand
            )
        self.assertEqual(slots, before)

    def test_profile_selection_does_not_autodetect_atom_bundle(self):
        from atom_dictionary import decode_slot_value
        v = self.vector("x64-no-profile-autodetect")
        with self.assertRaises(ValueError):
            decode_slot_value(self.payload(v), "opaque-arg-v1", self.dictionary)


if __name__ == "__main__":
    unittest.main(verbosity=2)
