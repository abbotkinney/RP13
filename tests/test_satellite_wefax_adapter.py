import io
import math
import struct
import unittest
import wave

from lweb_map_runtime import LWebMapRuntime
from lweb_resource_engine import LWebResourceEngine
from rp13_engine import UnifiedRP13Engine
from satellite_wefax_adapter import OrbitalPassWindow, SatelliteWefaxAdapter
from wefax_modem import WefaxDecodeError


def _make_wav(rows, sample_rate=8000, lpm=120, phasing_lines=60, include_stop=True):
    period = int(sample_rate * 60 / lpm)
    marker = int(sample_rate * 0.025)
    gray = []
    for i in range(sample_rate * 5):
        gray.append(255.0 if int(i * 300 / sample_rate * 2) & 1 else 0.0)
    for _ in range(phasing_lines):
        gray.extend([255.0] * marker)
        gray.extend([0.0] * (period - marker))
    for row in rows:
        gray.extend([255.0] * marker)
        for i in range(period - marker):
            x = i * (len(row) - 1) / max(1, period - marker - 1)
            left = int(x)
            right = min(len(row) - 1, left + 1)
            f = x - left
            gray.append(row[left] * (1 - f) + row[right] * f)
    if include_stop:
        for i in range(sample_rate * 5):
            gray.append(255.0 if int(i * 450 / sample_rate * 2) & 1 else 0.0)
    gray.extend([0.0] * sample_rate)
    phase = 0.0
    pcm = bytearray()
    for value in gray:
        frequency = 1500.0 + value * 800.0 / 255.0
        phase += 2 * math.pi * frequency / sample_rate
        if phase >= 2 * math.pi:
            phase -= 2 * math.pi
        pcm.extend(struct.pack("<h", int(12000 * math.sin(phase))))
    out = io.BytesIO()
    with wave.open(out, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sample_rate)
        wf.writeframes(bytes(pcm))
    return out.getvalue()


class SatelliteWefaxAdapterTests(unittest.TestCase):
    def setUp(self):
        anchors = struct.pack(">ii", 340536910, -1182427660)
        self.rp13 = UnifiedRP13Engine(anchors)
        self.resources = LWebResourceEngine()
        self.resources.register_namespace("sat.la.local", allow_unsigned=True)
        self.runtime = LWebMapRuntime(self.rp13, self.resources)
        self.adapter = SatelliteWefaxAdapter(self.runtime, min_elevation_deg=15)
        self.pass_win = OrbitalPassWindow(
            satellite_name="TEST-LEO", norad_id=99999, carrier_hz=145_825_000,
            aos_ms=100_000, los_ms=700_000, max_elevation_deg=62.5,
            range_rate_km_s=-4.2,
        )

    def test_pass_window_gating_is_only_a_predicate(self):
        self.assertFalse(self.adapter.should_wake_sdr(self.pass_win, 50_000))
        self.assertTrue(self.adapter.should_wake_sdr(self.pass_win, 350_000))
        low = OrbitalPassWindow(
            "LOW", 99998, 145_000_000, 100_000, 700_000, 10, 0
        )
        self.assertFalse(self.adapter.should_wake_sdr(low, 350_000))

    def test_doppler_sign_and_magnitude(self):
        nominal = 145_825_000.0
        approaching = self.adapter.doppler_corrected_carrier_hz(nominal, -4.2)
        receding = self.adapter.doppler_corrected_carrier_hz(nominal, 4.2)
        self.assertGreater(approaching, nominal)
        self.assertLess(receding, nominal)
        self.assertAlmostEqual(approaching - nominal, 2043.0, delta=2.0)

    def test_receive_only_image_publication_and_revision(self):
        wav = _make_wav([[0.0] * 80, [255.0] * 80])
        args = dict(
            pass_win=self.pass_win, wav_bytes=wav, now_ms=350_000,
            resource_name="lweb://sat.la.local/passes/99999/image.pgm",
            ioc=288, phasing_lines=60,
        )
        report = self.adapter.ingest_satellite_wefax_pass(**args)
        self.assertEqual(report["mode"], "receive-only")
        self.assertFalse(report["transmit_enabled"])
        self.assertFalse(hasattr(self.adapter, "prepare_leo_uplink_burst"))
        self.assertEqual(report["image_height"], 2)
        self.assertEqual(report["revision"], 1)
        self.assertEqual(len(self.rp13.snapshot().get("framebuffer", [])), 0)
        again = self.adapter.ingest_satellite_wefax_pass(**args)
        self.assertEqual(again["revision"], 2)
        self.assertNotEqual(report["content_cid"], "")

    def test_incomplete_capture_is_not_published(self):
        wav = _make_wav([[0.0] * 80], include_stop=False)
        with self.assertRaises(WefaxDecodeError):
            self.adapter.ingest_satellite_wefax_pass(
                pass_win=self.pass_win, wav_bytes=wav, now_ms=350_000,
                resource_name="lweb://sat.la.local/incomplete.pgm",
                ioc=288, phasing_lines=60,
            )
        self.assertNotIn(
            self.resources.rid_for("lweb://sat.la.local/incomplete.pgm"),
            self.resources.manifests,
        )

    def test_out_of_window_and_bad_wav_rejected(self):
        with self.assertRaises(RuntimeError):
            self.adapter.ingest_satellite_wefax_pass(
                pass_win=self.pass_win, wav_bytes=b"bad", now_ms=50_000,
                resource_name="lweb://sat.la.local/outside.pgm",
            )
        with self.assertRaises(ValueError):
            self.adapter.ingest_satellite_wefax_pass(
                pass_win=self.pass_win, wav_bytes=b"not a wav", now_ms=350_000,
                resource_name="lweb://sat.la.local/bad.pgm",
            )

    def test_invalid_pass_and_doppler_inputs_rejected(self):
        with self.assertRaises(ValueError):
            OrbitalPassWindow("BAD", 1, 0, 100, 100, 30, 0)
        with self.assertRaises(ValueError):
            self.adapter.doppler_corrected_carrier_hz(145e6, float("nan"))


if __name__ == "__main__":
    unittest.main(verbosity=2)
