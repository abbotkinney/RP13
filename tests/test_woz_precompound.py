import unittest
from woz_precompound import Fax80SigilGrid, PreCompoundError, PreCompoundRP13, ReverseReversePointer

class PreCompoundTests(unittest.TestCase):
    def test_round_trip_and_zero_delta(self):
        seed = bytes(range(13)); tx = PreCompoundRP13(seed); rx = PreCompoundRP13(seed)
        target = bytes(range(13, 26)); delta = tx.encode_step(target)
        self.assertEqual(len(delta), 13)
        self.assertEqual(rx.decode_step(delta), target)
        self.assertEqual(tx.encode_step(target), bytes(13))
    def test_exact_lengths(self):
        with self.assertRaises(PreCompoundError): PreCompoundRP13(bytes(12))
        codec = PreCompoundRP13(bytes(13))
        with self.assertRaises(PreCompoundError): codec.encode_step(bytes(14))
        with self.assertRaises(PreCompoundError): codec.decode_step(bytes(12))
    def test_checkpoint_resynchronizes(self):
        tx = PreCompoundRP13(bytes(13)); rx = PreCompoundRP13(bytes(13))
        first = bytes([0xA5]) * 13; second = bytes([0x5A]) * 13
        self.assertEqual(rx.decode_step(tx.encode_step(first)), first)
        tx.encode_step(second); rx.reset(tx.checkpoint())
        third = bytes([0x33]) * 13
        self.assertEqual(rx.decode_step(tx.encode_step(third)), third)

class ReverseReverseTests(unittest.TestCase):
    def test_single_hop_round_trip(self):
        p = ReverseReversePointer(0xED5D)
        self.assertEqual(p.hop(0x0CBE), 0x0CBE)
        self.assertEqual(p.reverse(), 0xED5D)
    def test_same_edge_token_is_an_involution(self):
        p = ReverseReversePointer(0x1234); p.hop(0xABCD)
        self.assertEqual(p.reverse(), 0x1234)
        self.assertEqual(p.reverse(), 0xABCD)

class Fax80Tests(unittest.TestCase):
    def setUp(self):
        self.pattern = [(0xA5A5A5A5A5 ^ (r * 0x111111)) & ((1 << 40) - 1) for r in range(40)]
        self.grid = Fax80SigilGrid(); self.grid.set_sigil_pattern(self.pattern)
    def test_13_byte_row_and_crc(self):
        record = self.grid.pack_row(5)
        self.assertEqual(len(record), 13)
        index, packed = self.grid.unpack_row(record)
        self.assertEqual(index, 5); self.assertEqual(packed, self.grid.rows[5])
    def test_recover_single_missing_previous_row(self):
        for missing in range(39):
            index, visual = self.grid.heal_previous_row(self.grid.pack_row(missing + 1))
            self.assertEqual(index, missing); self.assertEqual(visual, self.pattern[missing])
    def test_crc_detects_corruption(self):
        damaged = bytearray(self.grid.pack_row(7)); damaged[4] ^= 1
        with self.assertRaisesRegex(ValueError, "CRC"): self.grid.unpack_row(damaged)
    def test_row_zero_has_no_predecessor(self):
        with self.assertRaises(ValueError): self.grid.heal_previous_row(self.grid.pack_row(0))

if __name__ == "__main__": unittest.main()
