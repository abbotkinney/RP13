import json
import unittest

from aprs_is_resource_adapter import APRSISResourceAdapter, parse_aprs_is_position
from lweb_resource_engine import LWebResourceEngine, ResourceError


class APRSISResourceAdapterTests(unittest.TestCase):
    def setUp(self):
        self.resources = LWebResourceEngine(max_resource_bytes=4096)
        self.resources.register_namespace("radio.example", allow_unsigned=True)
        self.adapter = APRSISResourceAdapter(
            self.resources, namespace_authority="radio.example"
        )

    def test_parses_uncompressed_position_and_preserves_original_packet(self):
        line = "KF6YQV-10>APLRG1,WIDE1-1:!3415.60N/11835.40W>LoRa iGate"
        position = parse_aprs_is_position(line)
        self.assertEqual(position.station, "KF6YQV-10")
        self.assertEqual(position.destination, "APLRG1")
        self.assertEqual(position.path, ("WIDE1-1",))
        self.assertAlmostEqual(position.latitude, 34.26)
        self.assertAlmostEqual(position.longitude, -118.59)
        self.assertEqual(position.symbol_table, "/")
        self.assertEqual(position.symbol, ">")
        self.assertEqual(position.comment, "LoRa iGate")
        self.assertEqual(position.raw_packet, line)

    def test_publishes_canonical_json_resource(self):
        line = "KF6YQV-10>APLRG1,TCPIP*:!3415.60N/11835.40W>LoRa iGate"
        receipt = self.adapter.ingest_line(line, now_s=1000)
        self.assertEqual(receipt.station, "KF6YQV-10")
        self.assertEqual(receipt.verification, "unverified-aprs-is")
        self.assertEqual(receipt.manifest.canonical_name,
                         "lweb://radio.example/aprs/stations/KF6YQV-10")
        self.assertEqual(receipt.manifest.revision, 1)
        self.assertEqual(receipt.manifest.expires_at, 87400)
        body = self.resources.objects[receipt.manifest.cid]
        document = json.loads(body)
        self.assertEqual(document["feed"], "APRS-IS")
        self.assertEqual(document["source_verification"], "unverified-aprs-is")
        self.assertEqual(document["raw_packet"], line)
        self.assertAlmostEqual(document["latitude"], 34.26)
        self.assertAlmostEqual(document["longitude"], -118.59)

    def test_same_station_uses_monotonic_revisions(self):
        first = self.adapter.ingest_line(
            "KF6YQV-10>APLRG1:!3415.60N/11835.40W>one", now_s=1000
        )
        second = self.adapter.ingest_line(
            "KF6YQV-10>APLRG1:!3415.61N/11835.41W>two", now_s=1001
        )
        self.assertEqual((first.manifest.revision, second.manifest.revision), (1, 2))

    def test_comments_and_unsupported_packet_types_are_ignored(self):
        self.assertIsNone(parse_aprs_is_position("# logresp guest verified"))
        self.assertIsNone(parse_aprs_is_position(
            "N0CALL>APRS:>status text"
        ))
        self.assertIsNone(parse_aprs_is_position(
            "N0CALL>APRS:}OTHER>APRS:!3415.60N/11835.40W>wrapped"
        ))

    def test_bad_coordinates_are_rejected(self):
        with self.assertRaisesRegex(ValueError, "out of range"):
            parse_aprs_is_position("N0CALL>APRS:!3460.00N/11835.40W>bad")
        with self.assertRaisesRegex(ValueError, "out of range"):
            parse_aprs_is_position("N0CALL>APRS:!3415.60N/11860.00W>bad")

    def test_input_bounds_and_ascii_are_enforced(self):
        with self.assertRaisesRegex(ValueError, "exceeds"):
            parse_aprs_is_position("A" * 513)
        with self.assertRaisesRegex(ValueError, "ASCII"):
            parse_aprs_is_position("N0CALL>APRS:!3415.60N/11835.40W>café")
        with self.assertRaisesRegex(ValueError, "exactly one line"):
            parse_aprs_is_position("N0CALL>APRS:!3415.60N/11835.40W>ok\\nN0CALL>APRS:>x")

    def test_revisions_and_feed_timestamp_are_validated(self):
        with self.assertRaises(ValueError):
            self.adapter.ingest_line(
                "N0CALL>APRS:!3415.60N/11835.40W>x", now_s=-1
            )

    def test_namespace_must_be_registered(self):
        with self.assertRaises(ResourceError):
            APRSISResourceAdapter(
                self.resources, namespace_authority="missing.example"
            )


if __name__ == "__main__":
    unittest.main()
