import unittest

import rp13_codec as codec
from atom_dictionary import AtomDictionary
from rp13_state_engine import ApplyResult, StateEngine


class AtomStateIntegrationTests(unittest.TestCase):
    def test_web_patch_ex_resolves_four_local_atoms_without_wire_change(self):
        dictionary = AtomDictionary.from_mapping({
            1: "RAIN", 2: "ING", 3: "OVER", 4: "VENICE"
        })
        engine = StateEngine(codec.pack_anchor(340000000, -1184000000))
        engine.register_dictionary("weather-v1", dictionary)
        engine.register_template(
            7, slots={3}, actions=set(),
            slot_encodings={3: "atom-seq-u16x4"},
            dictionary_id="weather-v1"
        )
        self.assertEqual(
            engine.apply(codec.pack_web_open(1, 7, 42, 0, 0, "weather"), 1000).reason,
            ApplyResult.APPLIED
        )
        payload = dictionary.encode_refs([1, 2, 3, 4])
        frame = codec.encode(codec.OP_WEB_PATCH_EX,
                             (42).to_bytes(2, "big") + bytes((1, 3)) + payload)
        self.assertEqual(len(frame), 13)
        result = engine.apply(frame, 1010)
        self.assertEqual(result.reason, ApplyResult.APPLIED)
        self.assertEqual(engine.pages[(42, 1)].slots[3], "RAININGOVERVENICE")

    def test_missing_or_incompatible_dictionary_fails_closed(self):
        dictionary = AtomDictionary.from_mapping({1: "OK"})
        engine = StateEngine(codec.pack_anchor(340000000, -1184000000))
        engine.register_template(
            1, slots={1}, actions=set(),
            slot_encodings={1: "atom-seq-u16x4"}, dictionary_id="missing"
        )
        engine.apply(codec.pack_web_open(1, 1, 7, 0, 0, "page"), 1000)
        payload = (1).to_bytes(2, "big") + bytes(6)
        frame = codec.encode(codec.OP_WEB_PATCH_EX,
                             (7).to_bytes(2, "big") + bytes((1, 1)) + payload)
        self.assertEqual(engine.apply(frame, 1001).reason,
                         ApplyResult.DROP_PREREQ_MISMATCH)


if __name__ == "__main__":
    unittest.main()
