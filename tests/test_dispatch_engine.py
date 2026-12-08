import unittest

import rp13_codec as codec
from dispatch_engine import DISPATCH, DispatchStateEngine
from rp13_state_engine import ApplyResult, StateEngine


class DispatchParityTests(unittest.TestCase):
    def test_dispatch_has_all_256_entries_and_rejects_versions(self):
        self.assertEqual(len(DISPATCH), 256)
        engine = DispatchStateEngine(codec.pack_anchor(340000000, -1184000000))
        for header in (0x00, 0x02, 0x40, 0x51, 0xFF):
            frame = bytes((header,)) + bytes(12)
            self.assertEqual(engine.apply(frame, 1000).reason,
                             ApplyResult.DROP_MALFORMED)

    def test_known_opcode_uses_authoritative_admission_rules(self):
        anchors = codec.pack_anchor(340000000, -1184000000)
        engine = DispatchStateEngine(anchors)
        engine.register_template(1, slots={1}, actions={1})
        baseline = StateEngine(anchors)
        baseline.register_template(1, slots={1}, actions={1})
        frames = [
            codec.pack_web_open(1, 1, 7, 0, 0, "home"),
            codec.pack_web_patch_ex(7, 1, 1, "OK"),
            codec.pack_web_action(1, 1, 9),
        ]
        for now, frame in enumerate(frames, start=1000):
            self.assertEqual(engine.apply(frame, now).reason,
                             baseline.apply(frame, now).reason)
        self.assertEqual(engine.state_digest(), baseline.state_digest())


if __name__ == "__main__":
    unittest.main()
