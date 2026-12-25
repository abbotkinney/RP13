"""Safety and determinism tests for the additive RP13 host bootstrap helper."""
import struct
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BUILDER = ROOT / "ops" / "host-node" / "build-host-anchors.py"


class HostAnchorBuilderTests(unittest.TestCase):
    def test_generates_canonical_big_endian_anchor_bytes(self):
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / "anchors.bin"
            result = subprocess.run(
                [sys.executable, str(BUILDER), "--output", str(output)],
                cwd=ROOT, capture_output=True, text=True, check=False,
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            data = output.read_bytes()
            self.assertEqual(len(data) % 8, 0)
            self.assertGreater(len(data), 0)
            first_lat, first_lon = struct.unpack("!ii", data[:8])
            self.assertEqual(first_lat, round(33.95 * 1e7))
            self.assertEqual(first_lon, round(-118.5 * 1e7))

    def test_identical_existing_output_is_safe_and_idempotent(self):
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / "anchors.bin"
            first = subprocess.run(
                [sys.executable, str(BUILDER), "--output", str(output)],
                cwd=ROOT, capture_output=True, text=True, check=False,
            )
            self.assertEqual(first.returncode, 0, first.stderr)
            original = output.read_bytes()
            second = subprocess.run(
                [sys.executable, str(BUILDER), "--output", str(output)],
                cwd=ROOT, capture_output=True, text=True, check=False,
            )
            self.assertEqual(second.returncode, 0, second.stderr)
            self.assertEqual(output.read_bytes(), original)
            self.assertIn("Already current", second.stdout)

    def test_symlink_output_is_refused_without_modifying_target(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            target = root / "keep.bin"
            output = root / "anchors.bin"
            sentinel = b"keep-existing-data"
            target.write_bytes(sentinel)
            try:
                output.symlink_to(target)
            except (OSError, NotImplementedError):
                self.skipTest("symlink creation is unavailable on this platform")
            result = subprocess.run(
                [sys.executable, str(BUILDER), "--output", str(output)],
                cwd=ROOT, capture_output=True, text=True, check=False,
            )
            self.assertEqual(result.returncode, 2)
            self.assertEqual(target.read_bytes(), sentinel)
            self.assertIn("symlink", result.stderr.lower())

    def test_different_existing_output_is_never_overwritten(self):
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / "anchors.bin"
            sentinel = b"keep-existing-data"
            output.write_bytes(sentinel)
            result = subprocess.run(
                [sys.executable, str(BUILDER), "--output", str(output)],
                cwd=ROOT, capture_output=True, text=True, check=False,
            )
            self.assertEqual(result.returncode, 2)
            self.assertEqual(output.read_bytes(), sentinel)
            self.assertIn("Refusing to overwrite", result.stderr)


if __name__ == "__main__":
    unittest.main()
