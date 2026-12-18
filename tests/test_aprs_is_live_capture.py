import json
import tempfile
import unittest
from pathlib import Path

from aprs_is_live_capture import capture_lines
from aprs_is_resource_adapter import APRSISResourceAdapter
from lweb_resource_engine import LWebResourceEngine


class APRSISLiveCaptureTests(unittest.TestCase):
    def test_capture_writes_latest_station_resources_as_one_json_file(self):
        resources = LWebResourceEngine(max_resource_bytes=4096)
        resources.register_namespace("aprs.local", allow_unsigned=True)
        adapter = APRSISResourceAdapter(resources, namespace_authority="aprs.local")
        lines = [
            b"# server ready\\r\\n",
            b"KF6YQV-10>APLRG1:!3415.60N/11835.40W>old\\r\\n",
            b"KF6YQV-10>APLRG1:!3415.61N/11835.41W>new\\r\\n",
        ]
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / "aprs.json"
            counts = capture_lines(
                lines, adapter, resources, output, now_fn=lambda: 1800000000
            )
            bundle = json.loads(output.read_text(encoding="ascii"))
        self.assertEqual(counts["accepted_position_reports"], 2)
        self.assertEqual(counts["ignored_non_position_lines"], 1)
        self.assertEqual(bundle["statistics"]["latest_station_resources"], 1)
        self.assertEqual(bundle["resources"][0]["manifest"]["revision"], 2)
        self.assertEqual(bundle["resources"][0]["document"]["comment"], "new")

    def test_capture_records_rejected_lines(self):
        resources = LWebResourceEngine(max_resource_bytes=4096)
        resources.register_namespace("aprs.local", allow_unsigned=True)
        adapter = APRSISResourceAdapter(resources, namespace_authority="aprs.local")
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / "aprs.json"
            counts = capture_lines(
                ["bad packet"], adapter, resources, output, now_fn=lambda: 1800000000
            )
            bundle = json.loads(output.read_text(encoding="ascii"))
        self.assertEqual(counts["rejected_lines"], 1)
        self.assertEqual(bundle["errors"], [
            "line 1: malformed APRS-IS TNC2 packet"
        ])


if __name__ == "__main__":
    unittest.main()
