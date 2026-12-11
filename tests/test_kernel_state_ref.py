import unittest
from rp13_codec import encode_reverse_pointer
from integrations.kernel_state_ref import StateBinding, resolve_kernel_state_reference

class KernelReferenceTests(unittest.TestCase):
    def setUp(self):
        self.anchors = [{"lat_e7": 339911000, "lon_e7": -1184695000}]
        self.registry = {17: StateBinding("node-7", "sensor/temp-1",
            "sha256:" + "a"*64, "sensor-state/1", 4)}

    def test_resolves_receiver_local_state_binding(self):
        frame = encode_reverse_pointer(3, 0, 2, -3, 17)
        result = resolve_kernel_state_reference(frame, self.anchors, self.registry)
        self.assertEqual(result.machine_id, "node-7")
        self.assertEqual(result.resource_id, "sensor/temp-1")
        self.assertEqual(result.latitude_e7, 339910997)
        self.assertFalse(hasattr(result, "authorized"))

    def test_unknown_state_id_is_not_guessed(self):
        frame = encode_reverse_pointer(3, 0, 0, 0, 18)
        with self.assertRaisesRegex(ValueError, "unknown receiver-side"):
            resolve_kernel_state_reference(frame, self.anchors, self.registry)

    def test_bad_digest_binding_rejected(self):
        self.registry[17] = StateBinding("node-7", "sensor/temp-1", "weak",
                                         "sensor-state/1", 4)
        frame = encode_reverse_pointer(3, 0, 0, 0, 17)
        with self.assertRaisesRegex(ValueError, "SHA-256"):
            resolve_kernel_state_reference(frame, self.anchors, self.registry)

    def test_malformed_or_wrong_mode_frame_rejected(self):
        with self.assertRaises(ValueError):
            resolve_kernel_state_reference(b"short", self.anchors, self.registry)
        frame = bytearray(encode_reverse_pointer(3, 0, 0, 0, 17))
        frame[0] = 0x10
        with self.assertRaises(ValueError):
            resolve_kernel_state_reference(bytes(frame), self.anchors, self.registry)

if __name__ == "__main__":
    unittest.main()
