"""Repeatable receiver-side reverse-pointer round-trip tests."""
import unittest

from gen_anchors import (MIN_LAT, MAX_LAT, MIN_LON, MAX_LON, STEP_METERS,
                         build_anchor_grid, gps_to_rev_ptr)
from rp13_codec import encode_reverse_pointer, decode_reverse_pointer


class ReversePointerTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.anchors, cls.dlat, cls.dlon, cls.cols, cls.rows = build_anchor_grid(
            MIN_LAT, MAX_LAT, MIN_LON, MAX_LON, STEP_METERS)

    def round_trip(self, lat, lon, node=3, state=42):
        idx, dx, dy = gps_to_rev_ptr(
            lat, lon, self.anchors, MIN_LAT, MAX_LAT, MIN_LON, MAX_LON,
            self.dlat, self.dlon, self.cols, self.rows)
        frame = encode_reverse_pointer(node, idx, dx, dy, state)
        self.assertEqual(len(frame), 13)
        decoded = decode_reverse_pointer(frame, self.anchors)
        self.assertEqual(decoded["rev_ptr"], idx)
        self.assertEqual(decoded["node"], node)
        self.assertEqual(decoded["state_id"], state)
        self.assertEqual(decoded["lat_e7"], round(lat * 1e7))
        self.assertEqual(decoded["lon_e7"], round(lon * 1e7))
        return decoded

    def test_center_and_negative_offsets(self):
        self.round_trip(34.0123456, -118.3456789)

    def test_bounding_box_corners(self):
        for lat, lon in ((MIN_LAT, MIN_LON), (MIN_LAT, MAX_LON),
                         (MAX_LAT, MIN_LON), (MAX_LAT, MAX_LON)):
            with self.subTest(lat=lat, lon=lon):
                self.round_trip(lat, lon)

    def test_frame_is_not_text(self):
        frame = encode_reverse_pointer(1, 0, -123, 456, 7, b"\x01\x02\x03\x04")
        decoded = decode_reverse_pointer(frame, self.anchors)
        self.assertEqual(decoded["aux"], b"\x01\x02\x03\x04")
        self.assertNotIn("text", decoded)
        self.assertEqual(len(frame), 13)

    def test_rejects_wrong_length(self):
        with self.assertRaises(ValueError):
            decode_reverse_pointer(b"hello", self.anchors)

    def test_rejects_wrong_mode(self):
        with self.assertRaises(ValueError):
            decode_reverse_pointer(bytes(13), self.anchors)

    def test_rejects_unknown_anchor(self):
        frame = encode_reverse_pointer(1, 65535, 0, 0, 0)
        with self.assertRaises(ValueError):
            decode_reverse_pointer(frame, self.anchors)

    def test_rejects_offset_overflow(self):
        with self.assertRaises(ValueError):
            encode_reverse_pointer(1, 0, 32768, 0, 0)

    def test_rejects_coordinates_outside_configured_area(self):
        with self.assertRaises(ValueError):
            gps_to_rev_ptr(0, 0, self.anchors, MIN_LAT, MAX_LAT,
                           MIN_LON, MAX_LON, self.dlat, self.dlon,
                           self.cols, self.rows)


if __name__ == "__main__":
    unittest.main()
