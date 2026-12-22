import unittest
import rp13_codec as c
import lweb13_codec as web

class LWeb13UnifiedTests(unittest.TestCase):
 def test_web_action_layout(self):
  body=bytes([1,10])+bytes.fromhex("0007")+b"OK_PING\\0"
  f=c.encode(c.OP_WEB_ACTION,body); d=c.decode(f)
  self.assertEqual(d["sender_id"],7); self.assertEqual(d["btn_id"],10)

 def test_web_open_layout(self):
  body=bytes([1,1])+bytes.fromhex("0001")+bytes([2,0])+b"home\\0\\0"
  d=c.decode(c.encode(c.OP_WEB_OPEN,body)); self.assertEqual(d["slug_short"],"home")

 def test_web_action_with_trailing_mnp_byte(self):
  packet=web.encode_web_action_mnp(1,10,7,b"OK_PING\\0",mnp_verb=c.MNP_INTENT,polarity=1,context=2)
  self.assertEqual(len(packet),14)
  self.assertEqual(packet[:13],web.encode_web_action(1,10,7,b"OK_PING\\0"))
  decoded=web.decode_web_frame(packet)
  self.assertEqual(decoded["sender_id"],7)
  self.assertEqual(decoded["mnp_verb"],c.MNP_INTENT)
  self.assertEqual(decoded["mnp_polarity"],1)
  self.assertEqual(decoded["mnp_context"],2)

if __name__=="__main__": unittest.main()
