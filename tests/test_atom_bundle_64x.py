import json
import unittest
from pathlib import Path

from atom_dictionary import AtomDictionary, PrereqMismatchError


class AtomBundle64xTests(unittest.TestCase):
    def setUp(self):
        self.dictionary, _ = AtomDictionary.compile(
            ["CACHE_NEAR", "NORTH_RIDGE", "ACTIVE"], version=2)

    def test_valid_variant_42_exact_payload_and_tokens(self):
        payload = bytes.fromhex("ff02a80010008000")
        self.assertEqual(
            self.dictionary.encode_bundle_64x(42, ["CACHE_NEAR", "NORTH_RIDGE"]),
            payload,
        )
        variant, tokens = self.dictionary.decode_bundle_64x(payload, min_dict_version=2)
        self.assertEqual(variant, 42)
        self.assertEqual(tokens, ["CACHE_NEAR", "NORTH_RIDGE"])

    def test_shared_vectors_decode_and_reject(self):
        root = Path(__file__).resolve().parents[1]
        vectors = json.loads((root / "vectors.json").read_text(encoding="utf-8"))
        for vector in vectors["atom_bundle_64x_vectors"]:
            if vector["name"].endswith("unconfigured_utf8_slot"):
                # Profile selection belongs to the state engine; the 64x decoder
                # must not be used for this ordinary UTF-8 slot.
                continue
            with self.subTest(vector=vector["name"]):
                frame = bytes.fromhex(vector["frame_hex"])
                self.assertEqual(len(frame), 13)
                payload = frame[5:13]
                expected = vector["expected_result"]
                if expected in ("APPLIED", "DECODED"):
                    dictionary = self.dictionary
                    if vector.get("dictionary_count"):
                        dictionary = AtomDictionary(2, {16383: "ATOM_16383"}, 0)
                    variant, tokens = dictionary.decode_bundle_64x(payload)
                    self.assertEqual(variant, vector["expected_variant_64"])
                    self.assertEqual(tokens, vector["expected_tokens"])
                else:
                    with self.assertRaises(PrereqMismatchError):
                        self.dictionary.decode_bundle_64x(payload)

    def test_section_12_4_profile_vectors_are_machine_readable(self):
        root = Path(__file__).resolve().parents[1]
        vectors = json.loads((root / "vectors.json").read_text(encoding="utf-8"))
        profile = vectors["atom_bundle_64x_profile"]
        self.assertEqual(profile["allowed_slots"], [2, 3, 4])
        self.assertEqual(profile["min_dict_version"], 2)
        for vector in profile["vectors"]:
            if vector["slot_profile"] != "atom-bundle-64x-v1":
                continue  # Profile dispatch is exercised by the state-engine tests.
            payload = bytes.fromhex(vector["frame_hex"])[5:13]
            if vector["expected_result"] == "APPLIED":
                variant, tokens = self.dictionary.decode_bundle_64x(payload)
                self.assertEqual(variant, vector["expected_variant_64"])
                self.assertEqual(tokens, vector["expected_tokens"])
            else:
                with self.assertRaises(PrereqMismatchError):
                    self.dictionary.decode_bundle_64x(payload)

    def test_atomic_commit_and_rollback(self):
        valid = bytes.fromhex("ff02a80010008000")
        slots = {2: "old-2", 3: "old-3", 4: "old-4"}
        expansion = lambda variant, tokens: {
            2: tokens[0], 3: tokens[1], 4: f"VARIANT_{variant}"
        }
        self.dictionary.apply_bundle_64x_atomic(
            valid, slots, {2, 3, 4}, expansion)
        self.assertEqual(slots, {
            2: "CACHE_NEAR", 3: "NORTH_RIDGE", 4: "VARIANT_42"
        })

        before = dict(slots)
        invalid_atom = bytes.fromhex("ff0214001018c000")
        with self.assertRaises(PrereqMismatchError):
            self.dictionary.apply_bundle_64x_atomic(
                invalid_atom, slots, {2, 3, 4}, expansion)
        self.assertEqual(slots, before)

    def test_invalid_expansion_target_rolls_back_every_slot(self):
        payload = bytes.fromhex("ff02a80010008000")
        slots = {2: "keep-2", 3: "keep-3"}
        with self.assertRaises(PrereqMismatchError):
            self.dictionary.apply_bundle_64x_atomic(
                payload, slots, {2, 3},
                lambda variant, tokens: {2: "would-change", 4: "undeclared"})
        self.assertEqual(slots, {2: "keep-2", 3: "keep-3"})

    def test_minimum_dictionary_version_is_enforced(self):
        old, _ = AtomDictionary.compile(["CACHE_NEAR"], version=1)
        with self.assertRaises(ValueError):
            old.encode_bundle_64x(0, ["CACHE_NEAR"])
        with self.assertRaises(PrereqMismatchError):
            self.dictionary.decode_bundle_64x(
                bytes.fromhex("ff01a80010008000"), min_dict_version=2)


if __name__ == "__main__":
    unittest.main()
