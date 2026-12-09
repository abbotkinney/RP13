import json
import unittest
from pathlib import Path
import rp13e

DATA = json.loads((Path(__file__).parent / "rp13e_vectors.json").read_text())
FIX = DATA["fixture"]
PSK = bytes.fromhex(FIX["psk_hex"])
ANCHORS = int(FIX["anchors_crc32_hex"], 16)
ATOMS = int(FIX["atoms_crc32_hex"], 16)
INNER = bytes.fromhex(FIX["inner_hex"])

class RP13ETests(unittest.TestCase):
    def test_valid_vector(self):
        v = DATA["vectors"][0]
        frame = rp13e.encode_auth(PSK, ANCHORS, ATOMS, FIX["key_epoch"],
                                  FIX["ctx_sel"], 1, INNER)
        self.assertEqual(frame.hex(), v["frame_hex"])
        decoded, counter = rp13e.decode_auth(frame, PSK, ANCHORS, ATOMS,
                                              FIX["key_epoch"], FIX["ctx_sel"])
        self.assertEqual(decoded, INNER)
        self.assertEqual(counter, 1)
        self.assertEqual(len(frame), 19)

    def test_replay(self):
        frame = bytes.fromhex(DATA["vectors"][1]["frame_hex"])
        with self.assertRaisesRegex(ValueError, "DROP_REPLAY"):
            rp13e.decode_auth(frame, PSK, ANCHORS, ATOMS, FIX["key_epoch"],
                              FIX["ctx_sel"], last_counter=1)

    def test_bad_tag(self):
        frame = bytes.fromhex(DATA["vectors"][2]["frame_hex"])
        with self.assertRaisesRegex(ValueError, "DROP_BAD_TAG"):
            rp13e.decode_auth(frame, PSK, ANCHORS, ATOMS, FIX["key_epoch"], FIX["ctx_sel"])

    def test_wrong_context(self):
        frame = bytes.fromhex(DATA["vectors"][3]["frame_hex"])
        with self.assertRaisesRegex(ValueError, "DROP_CONTEXT"):
            rp13e.decode_auth(frame, PSK, ANCHORS, ATOMS, FIX["key_epoch"], 4)

    def test_v1_downgrade_rejected(self):
        frame = bytes.fromhex(DATA["vectors"][4]["frame_hex"])
        with self.assertRaisesRegex(ValueError, "DROP_LENGTH"):
            rp13e.decode_auth(frame, PSK, ANCHORS, ATOMS, FIX["key_epoch"], FIX["ctx_sel"])

    def test_table_fingerprint_mismatch(self):
        frame = bytes.fromhex(DATA["vectors"][5]["frame_hex"])
        with self.assertRaisesRegex(ValueError, "DROP_BAD_TAG"):
            rp13e.decode_auth(frame, PSK, ANCHORS, ATOMS ^ 1,
                              FIX["key_epoch"], FIX["ctx_sel"])

if __name__ == "__main__":
    unittest.main(verbosity=2)
