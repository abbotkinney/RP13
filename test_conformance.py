#!/usr/bin/env python3
"""Golden-vector and Postel receiver fuzzer for RFC0001-DRAFT."""
import json, random, unittest
from pathlib import Path
import rp13_codec as codec
ROOT=Path(__file__).resolve().parent
class Conformance(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.data=json.loads((ROOT/"vectors.json").read_text())
    def test_all_vectors(self):
        for v in self.data["vectors"]:
            with self.subTest(vector=v["name"]):
                raw=bytes.fromhex(v["hex"])
                self.assertEqual(len(raw),13 if v["expected"].get("action")!="DROP" else 13)
                got=codec.decode(raw,strict=False)
                exp=v["expected"]
                if exp.get("action")=="DROP":
                    self.assertIsNone(got); continue
                self.assertIsNotNone(got)
                self.assertEqual(got["version"],exp["ver"])
                self.assertEqual(got["opcode"],int(exp["opcode"],16))
                for key in ("node_id","caps_mask","uptime_s","lat_e7","lon_e7","tick","anchor_idx","dx_i16","dy_i16","state_id","row_y","page_id","tpl_id","theme","flags","slot_id","chunk_idx","sender_id"):
                    if key in exp: self.assertEqual(got[key],exp[key])
                if "table_hash" in exp: self.assertEqual(got["table_hash"],int(exp["table_hash"],16))
                if "aux_hex" in exp: self.assertEqual(got["aux"].hex(),exp["aux_hex"])
                if "xor_mask_hex" in exp: self.assertEqual(got["xor_mask"].hex(),exp["xor_mask_hex"])
                if "slug_short" in exp: self.assertEqual(got["slug_short"],exp["slug_short"])
                if "utf8_text" in exp: self.assertEqual(got["utf8_bytes"].rstrip(bytes([0])).decode(),exp["utf8_text"])
                if "arg_ascii" in exp: self.assertEqual(got["arg_bytes"].rstrip(bytes([0])).decode(),exp["arg_ascii"])
    def test_exact_encoder_round_trip(self):
        for v in self.data["vectors"]:
            raw=bytes.fromhex(v["hex"])
            if v["expected"].get("action")=="DROP": continue
            got=codec.decode(raw)
            self.assertEqual(codec.encode(got["opcode"],got["body"]),raw)
    def test_postels_law_fuzzer(self):
        rng=random.Random(0x13C0DE)
        accepted=0
        for _ in range(20000):
            n=rng.choice([0,1,12,13,14,19,32])
            packet=bytes(rng.getrandbits(8) for _ in range(n))
            try: result=codec.decode(packet,strict=False)
            except Exception as exc: self.fail(f"receiver crashed on fuzz input: {exc!r}")
            if n!=13: self.assertIsNone(result)
            elif packet[0]>>6!=0 or (packet[0]&0x3f) not in codec.KNOWN_OPS: self.assertIsNone(result)
            elif result is not None: accepted+=1
        self.assertGreater(accepted,0)
    def test_bad_lengths_strict_encoder_and_decoder(self):
        for n in (0,1,12,14,19,255):
            self.assertIsNone(codec.decode(bytes(n),strict=False))
            with self.assertRaises(ValueError): codec.decode(bytes(n),strict=True)
        with self.assertRaises(ValueError): codec.encode(0x01,b"short")
        with self.assertRaises(ValueError): codec.encode(0x3f,b"\\0"*12)
if __name__=="__main__": unittest.main(verbosity=2)
