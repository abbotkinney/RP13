import unittest

from aprs_is_export import export_aprs_lines


class APRSISExportTests(unittest.TestCase):
    def test_exports_one_latest_json_resource_per_station(self):
        lines = [
            "# logresp guest verified",
            "KF6YQV-10>APLRG1:!3415.60N/11835.40W>old",
            "N0CALL>APRS:>status only",
            "KF6YQV-10>APLRG1:!3415.61N/11835.41W>new",
            "W6ABC>APRS:!3400.00N/11800.00W>another station",
        ]
        bundle = export_aprs_lines(lines, now_s=1800000000)
        self.assertEqual(bundle["schema"], "lweb.aprs.resource-export.v1")
        self.assertEqual(bundle["trust"], "unverified-aprs-is")
        self.assertEqual(bundle["statistics"], {
            "accepted_position_reports": 3,
            "ignored_non_position_lines": 2,
            "rejected_lines": 0,
            "latest_station_resources": 2,
        })
        resources = {item["document"]["station"]: item for item in bundle["resources"]}
        self.assertEqual(resources["KF6YQV-10"]["manifest"]["revision"], 2)
        self.assertEqual(resources["KF6YQV-10"]["document"]["comment"], "new")
        self.assertEqual(resources["W6ABC"]["manifest"]["revision"], 1)

    def test_rejected_lines_are_counted_and_reported(self):
        bundle = export_aprs_lines(
            ["not a packet", "N0CALL>APRS:!3415.60N/11835.40W>valid"],
            now_s=1800000000,
        )
        self.assertEqual(bundle["statistics"]["rejected_lines"], 1)
        self.assertEqual(bundle["statistics"]["accepted_position_reports"], 1)
        self.assertEqual(bundle["errors"][0], "line 1: malformed APRS-IS TNC2 packet")

    def test_invalid_timestamp_is_rejected(self):
        with self.assertRaises(ValueError):
            export_aprs_lines([], now_s=-1)


if __name__ == "__main__":
    unittest.main()
