import unittest

from lweb13_codec import (
    ReversePointer, encode_pointer, decode_pointer, resolve_pointer
)


class ReversePointerTests(unittest.TestCase):
    def test_round_trip(self):
        original = ReversePointer(3, 513, -12, 27, 2, b"\x01\x02\x03\x04")
        self.assertEqual(decode_pointer(encode_pointer(original)), original)

    def test_exactly_13_bytes(self):
        packet = encode_pointer(ReversePointer(1, 4, 0, 0, 1))
        self.assertEqual(len(packet), 13)
        with self.assertRaises(ValueError):
            decode_pointer(packet[:-1])

    def test_reject_wrong_mode(self):
        packet = bytearray(encode_pointer(ReversePointer(1, 4, 0, 0, 1)))
        packet[0] = 0x10
        with self.assertRaises(ValueError):
            decode_pointer(bytes(packet))

    def test_resolves_shared_symbol_not_text(self):
        symbols = {4: {"name": "NETWORK_STATUS", "states": {0, 1, 2, 3}}}
        packet = encode_pointer(ReversePointer(1, 4, 0, 0, 2))
        result = resolve_pointer(packet, symbols)
        self.assertEqual(result["symbol"]["name"], "NETWORK_STATUS")
        self.assertEqual(result["state_id"], 2)

    def test_unknown_pointer_rejected(self):
        packet = encode_pointer(ReversePointer(1, 99, 0, 0, 1))
        with self.assertRaises(ValueError):
            resolve_pointer(packet, {})

    def test_unknown_state_rejected(self):
        symbols = {4: {"name": "NETWORK_STATUS", "states": {0, 1, 2, 3}}}
        packet = encode_pointer(ReversePointer(1, 4, 0, 0, 99))
        with self.assertRaises(ValueError):
            resolve_pointer(packet, symbols)


if __name__ == "__main__":
    unittest.main()
