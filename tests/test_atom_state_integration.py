import unittest
import json
from pathlib import Path
import rp13_codec as codec
from atom_dictionary import AtomDictionary
from rp13_state_engine import ApplyResult, StateEngine

class AtomStateIntegrationTests(unittest.TestCase):
    def test_atom_and_literal_0x23_slots(self):
        engine = StateEngine(codec.pack_anchor(340000000, -1184000000))
        dictionary, _ = AtomDictionary.compile(["RAIN", "TODAY"], version=3)
        engine.register_dictionary("weather-v3", dictionary)
        engine.register_template(1, slots={1, 2},
            slot_encodings={1: "atom-sentinel-v1"}, dictionary_id="weather-v3")
        self.assertEqual(engine.apply(codec.pack_web_open(1, 1, 7, 0, 0, "weather"), 1000).reason,
                         ApplyResult.APPLIED)
        payload = dictionary.encode_slot(["RAIN", "TODAY"])
        frame = codec.encode(codec.OP_WEB_PATCH_EX,
            (7).to_bytes(2, "big") + bytes((1, 1)) + payload)
        result = engine.apply(frame, 1010)
        self.assertEqual(result.reason, ApplyResult.APPLIED)
        self.assertEqual(result.value, "RAIN TODAY")
        literal = b"OK" + bytes(6)
        frame = codec.encode(codec.OP_WEB_PATCH_EX,
            (7).to_bytes(2, "big") + bytes((1, 2)) + literal)
        result = engine.apply(frame, 1020)
        self.assertEqual(result.reason, ApplyResult.APPLIED)
        self.assertEqual(result.value, "OK")

    def test_shared_atom_payload_vectors(self):
        root = Path(__file__).resolve().parents[1]
        fixture = json.loads((root / "vectors.json").read_text())
        for vector in fixture["atom_payload_vectors"]:
            with self.subTest(vector=vector["name"]):
                dictionary, _ = AtomDictionary.compile(
                    vector["dictionary"], version=vector["dictionary_version"])
                payload = bytes.fromhex(vector["payload_hex"])
                if vector["name"] == "legacy_literal_utf8":
                    self.assertEqual(dictionary.decode_slot(payload), vector["expected_text"])
                    continue
                try:
                    decoded = dictionary.decode_slot(payload)
                    self.assertEqual(vector["expected"], "APPLIED")
                    self.assertEqual(decoded, vector["expected_text"])
                except ValueError:
                    self.assertEqual(vector["expected"], "DROP_PREREQ_MISMATCH")

    def test_atom_version_mismatch_fails_closed(self):
        engine = StateEngine(codec.pack_anchor(340000000, -1184000000))
        dictionary, _ = AtomDictionary.compile(["RAIN"], version=2)
        engine.register_dictionary("weather-v2", dictionary)
        engine.register_template(1, slots={1},
            slot_encodings={1: "atom-sentinel-v1"}, dictionary_id="weather-v2")
        engine.apply(codec.pack_web_open(1, 1, 7, 0, 0, "weather"), 1000)
        payload = bytes.fromhex("ff01000100000000")
        frame = codec.encode(codec.OP_WEB_PATCH_EX,
            (7).to_bytes(2, "big") + bytes((1, 1)) + payload)
        result = engine.apply(frame, 1010)
        self.assertEqual(result.reason, ApplyResult.DROP_PREREQ_MISMATCH)
        self.assertNotIn(1, engine.pages[(7, 1)].slots)

if __name__ == "__main__":
    unittest.main()
