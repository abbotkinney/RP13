import json
import unittest
from pathlib import Path
from rp13_codec import decode_reverse_pointer

ROOT = Path(__file__).resolve().parents[1]
VECTORS = json.loads((ROOT / "vectors" / "reverse_pointer_v1.json").read_text())


class SharedReversePointerVectors(unittest.TestCase):
    def test_python_codec_conforms_to_shared_v1_vectors(self):
        for vector in VECTORS["cases"]:
            with self.subTest(vector=vector["id"]):
                frame = bytes.fromhex(vector["frame_hex"])
                if "expected_error" in vector:
                    with self.assertRaisesRegex(ValueError, vector["expected_error"]):
                        decode_reverse_pointer(frame, VECTORS["anchors"])
                    continue
                result = decode_reverse_pointer(frame, VECTORS["anchors"])
                for key, expected in vector["expected"].items():
                    actual = result[key].hex() if key == "aux" else result[key]
                    if key == "aux_hex":
                        self.assertEqual(result["aux"].hex(), expected)
                    else:
                        self.assertEqual(actual, expected)


if __name__ == "__main__":
    unittest.main()
