import unittest

import rp13_codec as codec
from atom_dictionary import AtomDictionary
from rp13_state_engine import ApplyResult, StateEngine


class AtomBundle64xStateTests(unittest.TestCase):
    def setUp(self):
        self.engine = StateEngine(codec.pack_anchor(340000000, -1184000000))
        dictionary, _ = AtomDictionary.compile(
            ["CACHE_NEAR", "NORTH_RIDGE", "ACTIVE"], version=2)
        self.engine.register_dictionary("geo-v2", dictionary)
        self.engine.register_template(
            1, slots={2, 3, 4, 5},
            slot_encodings={2: "atom-bundle-64x-v1", 5: "utf8-literal"},
            dictionary_id="geo-v2",
        )
        table = {variant: {} for variant in range(64)}
        table[42] = {
            ("CACHE_NEAR", "NORTH_RIDGE"): {
                2: "CACHE_NEAR", 3: "NORTH_RIDGE", 4: "VARIANT_42"
            }
        }
        self.engine.register_bundle_expansion(1, 2, table, min_dict_version=2)
        opened = codec.pack_web_open(1, 1, 10, 0, 0, "geocache")
        self.assertEqual(self.engine.apply(opened, 1000).reason, ApplyResult.APPLIED)

    def _patch(self, slot, payload):
        body = (10).to_bytes(2, "big") + bytes((1, slot)) + payload
        return codec.encode(codec.OP_WEB_PATCH_EX, body)

    def test_64x_bundle_commits_all_declared_slots(self):
        frame = self._patch(2, bytes.fromhex("ff02a80010008000"))
        result = self.engine.apply(frame, 1010)
        self.assertEqual(result.reason, ApplyResult.APPLIED)
        self.assertEqual(self.engine.pages[(10, 1)].slots, {
            2: "CACHE_NEAR", 3: "NORTH_RIDGE", 4: "VARIANT_42"
        })

    def test_unknown_atom_rolls_back_all_slots(self):
        page = self.engine.pages[(10, 1)]
        page.slots.update({2: "old-2", 3: "old-3", 4: "old-4"})
        before = dict(page.slots)
        frame = self._patch(2, bytes.fromhex("ff0214001018c000"))
        result = self.engine.apply(frame, 1010)
        self.assertEqual(result.reason, ApplyResult.DROP_PREREQ_MISMATCH)
        self.assertEqual(page.slots, before)

    def test_utf8_slot_rejects_atom_sentinel_as_malformed(self):
        frame = self._patch(5, bytes.fromhex("ff02a80010008000"))
        result = self.engine.apply(frame, 1010)
        self.assertEqual(result.reason, ApplyResult.DROP_MALFORMED)
        self.assertEqual(self.engine.pages[(10, 1)].slots, {})

    def test_atom_sentinel_v1_slot_does_not_autodetect_64x(self):
        frame = self._patch(6, bytes.fromhex("ff02a80010008000"))
        result = self.engine.apply(frame, 1010)
        self.assertEqual(result.reason, ApplyResult.DROP_PREREQ_MISMATCH)
        self.assertEqual(self.engine.pages[(10, 1)].slots, {})

    def test_missing_expansion_profile_rejects_without_mutation(self):
        self.engine.bundle_expansions.clear()
        frame = self._patch(2, bytes.fromhex("ff02a80010008000"))
        result = self.engine.apply(frame, 1010)
        self.assertEqual(result.reason, ApplyResult.DROP_PREREQ_MISMATCH)
        self.assertEqual(self.engine.pages[(10, 1)].slots, {})


if __name__ == "__main__":
    unittest.main()
