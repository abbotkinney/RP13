import unittest
import rp13_codec as codec
from serial_hello_world import SlipDecoder, hello_world_frames, slip_encode, make_receiver
from rp13_state_engine import ApplyResult

class SerialHelloWorldTests(unittest.TestCase):
    def test_slip_round_trip_and_fragmented_reads(self):
        frame = bytes([0x20, 0xC0, 0xDB]) + bytes(10)
        decoder = SlipDecoder()
        decoded = []
        for byte in slip_encode(frame):
            decoded.extend(decoder.feed(bytes([byte])))
        self.assertEqual(decoded, [frame])

    def test_bad_escape_and_oversize_frame_are_discarded(self):
        decoder = SlipDecoder()
        self.assertEqual(decoder.feed(bytes([0xC0, 0xDB, 0x00, 0xC0])), [])
        self.assertEqual(decoder.feed(bytes([0xC0]) + bytes(14) + bytes([0xC0])), [])

    def test_open_then_patch_updates_registered_local_slot(self):
        engine = make_receiver()
        opened, patched = hello_world_frames()
        self.assertEqual(len(opened), 13)
        self.assertEqual(len(patched), 13)
        self.assertEqual(engine.apply_frame(opened, 1000).reason, ApplyResult.APPLIED)
        outcome = engine.apply_frame(patched, 1010)
        self.assertEqual(outcome.reason, ApplyResult.APPLIED)
        self.assertEqual((outcome.node_id, outcome.page_id, outcome.slot_id, outcome.value),
                         (7, 1, 1, "READY"))
        self.assertEqual(engine.pages[(7, 1)].slots[1], "READY")

if __name__ == "__main__":
    unittest.main()
