import unittest

from lsi1 import (
    LSIError, LSIServiceManager, build_phase1_descriptor,
    decode_bytes_field, encode_bytes_field, parse_lsi1,
)


class LSI1Tests(unittest.TestCase):
    def test_phase1_descriptor_parses_and_is_deterministic(self):
        raw = build_phase1_descriptor()
        descriptor = parse_lsi1(raw)
        self.assertEqual(descriptor.services[0].service_id, 0xFF01)
        self.assertEqual(descriptor.services[0].methods[0].method_id, 1)
        self.assertEqual(parse_lsi1(raw).digest, descriptor.digest)

    def test_parser_rejects_bad_magic_offsets_and_reserved_bytes(self):
        raw = bytearray(build_phase1_descriptor())
        raw[0:4] = b"BAD!"
        with self.assertRaises(LSIError):
            parse_lsi1(raw)
        raw = bytearray(build_phase1_descriptor())
        raw[20:24] = (49).to_bytes(4, "big")
        with self.assertRaises(LSIError):
            parse_lsi1(raw)

    def test_dispatcher_validates_caller_schema_and_response(self):
        manager = LSIServiceManager(build_phase1_descriptor(), allowed_callers={0xFF01: {10}})
        manager.register_handler(0xFF01, 1, lambda payload, context: b"signed:" + payload)
        denied = manager.dispatch(caller_id=11, service_id=0xFF01, method_id=1,
                                  payload=encode_bytes_field(b"games\x00"), request_id="a")
        self.assertEqual(denied.status, "PERMISSION_DENIED")
        accepted = manager.dispatch(caller_id=10, service_id=0xFF01, method_id=1,
                                    payload=encode_bytes_field(b"games\x00"), request_id="b")
        self.assertEqual(accepted.status, "OK")
        self.assertEqual(decode_bytes_field(accepted.payload, 8192), b"signed:games\x00")

    def test_dispatcher_rejects_overlong_payload(self):
        manager = LSIServiceManager(build_phase1_descriptor(), allowed_callers={0xFF01: {10}})
        manager.register_handler(0xFF01, 1, lambda payload, context: payload)
        result = manager.dispatch(caller_id=10, service_id=0xFF01, method_id=1,
                                  payload=encode_bytes_field(b"1234567"), request_id="c")
        self.assertEqual(result.status, "RESOURCE_EXHAUSTED")


if __name__ == "__main__":
    unittest.main()
