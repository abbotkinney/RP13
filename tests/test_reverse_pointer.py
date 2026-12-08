import unittest
import rp13_codec as c
class RP13UnifiedTests(unittest.TestCase):
 def test_table_pointer_frame(self):
  body=b"\0\0"+(120).to_bytes(2,"big",signed=True)+(-45).to_bytes(2,"big",signed=True)+(7).to_bytes(2,"big")+bytes.fromhex("cafebabe")
  f=c.encode(c.OP_TABLE_PTR,body); d=c.decode(f)
  self.assertEqual(d["anchor_idx"],0); self.assertEqual(d["dx_i16"],120); self.assertEqual(d["dy_i16"],-45)
 def test_wrong_version_silently_dropped(self):
  self.assertIsNone(c.decode(bytes.fromhex("510000112233445566778899aa"),strict=False))
 def test_unknown_opcode_dropped(self):
  self.assertIsNone(c.decode(bytes([0x3f])+bytes(12),strict=False))
if __name__=="__main__": unittest.main()