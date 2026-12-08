import unittest
import rp13_codec as c
class LWeb13UnifiedTests(unittest.TestCase):
 def test_web_action_layout(self):
  body=bytes([1,10])+bytes.fromhex("0007")+b"OK_PING\0"
  f=c.encode(c.OP_WEB_ACTION,body); d=c.decode(f)
  self.assertEqual(d["sender_id"],7); self.assertEqual(d["btn_id"],10)
 def test_web_open_layout(self):
  body=bytes([1,1])+bytes.fromhex("0001")+bytes([2,0])+b"home\0\0"
  d=c.decode(c.encode(c.OP_WEB_OPEN,body)); self.assertEqual(d["slug_short"],"home")
if __name__=="__main__": unittest.main()