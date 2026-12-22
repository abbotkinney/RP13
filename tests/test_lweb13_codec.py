import unittest
import rp13_codec as c
import lweb13_codec as web

class LWeb13UnifiedTests(unittest.TestCase):
 def test_web_action_layout(self):
  body=bytes([1,10])+bytes.fromhex("0007")+b"OK_PING\0"
  f=c.encode(c.OP_WEB_ACTION,body); d=c.decode(f)
  self.assertEqual(d["sender_id"],7); self.assertEqual(d["btn_id"],10)

 def test_web_open_layout(self):
  body=bytes([1,1])+bytes.fromhex("0001")+bytes([2,0])+b"home\0\0"
  d=c.decode(c.encode(c.OP_WEB_OPEN,body)); self.assertEqual(d["slug_short"],"home")

 def test_web_action_with_trailing_mnp_byte(self):
  packet=web.encode_web_action_mnp(1,10,7,b"OK_PING\0",mnp_verb=c.MNP_INTENT,polarity=1,context=2)
  self.assertEqual(len(packet),14)
  self.assertEqual(packet[:13],web.encode_web_action(1,10,7,b"OK_PING\0"))
  decoded=web.decode_web_frame(packet)
  self.assertEqual(decoded["sender_id"],7)
  self.assertEqual(decoded["mnp_verb"],c.MNP_INTENT)
  self.assertEqual(decoded["mnp_polarity"],1)
  self.assertEqual(decoded["mnp_context"],2)


 def test_binary_arguments_are_returned_unchanged(self):
  raw=bytes([0x00,0xFF,0x41,0x00,0x80,0x7F,0xFE,0x01])
  frame=c.pack_web_action(1,2,7,raw)
  decoded=c.decode(frame)
  self.assertEqual(decoded["arg_bytes"],raw)
  self.assertIsNone(decoded["arg_ascii"])

 def test_web_patch_keeps_partial_utf8_bytes(self):
  fragment=bytes([0x61, 0x62, 0x63, 0xE2, 0x82])
  frame=c.pack_web_patch(1,2,0,fragment)
  decoded=c.decode(frame)
  self.assertEqual(decoded["utf8_bytes"],fragment+bytes(9-len(fragment)))
  self.assertIsNone(decoded["utf8_text"])


 def test_web_patch_text_truncates_at_utf8_boundary(self):
  frame=c.pack_web_patch(1,2,0,"12345678é")
  decoded=c.decode(frame)
  self.assertEqual(decoded["utf8_text"],"12345678")


 def test_web_action_accepts_ascii_string_arguments(self):
  frame=c.pack_web_action(1,10,7,"OK_PING")
  decoded=c.decode(frame)
  self.assertEqual(decoded["arg_ascii"],"OK_PING")
  with self.assertRaises(ValueError):
   c.pack_web_action(1,10,7,"café")
\nif __name__=="__main__": unittest.main()
