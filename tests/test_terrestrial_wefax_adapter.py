import io
import math
import struct
import unittest
import wave

from lweb_resource_engine import LWebResourceEngine
from terrestrial_wefax_adapter import TerrestrialWefaxAdapter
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
            fraction = x - left
            gray.append(row[left] * (1 - fraction) + row[right] * fraction)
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


class TerrestrialWefaxAdapterTests(unittest.TestCase):
    def setUp(self):
        self.resources = LWebResourceEngine()
        self.resources.register_namespace("fax.la.local", allow_unsigned=True)
        self.adapter = TerrestrialWefaxAdapter(self.resources)

    def test_receive_decode_publish_and_revision(self):
        wav = _make_wav([[0.0] * 80, [255.0] * 80])
        args = dict(
            wav_bytes=wav, received_at_ms=350_000,
            resource_name="lweb://fax.la.local/noaa/point-reyes/latest.pgm",
            source_id="kph-8073", station="NOAA Point Reyes",
            assigned_frequency_hz=17_151_200,
            carrier_frequency_hz=17_149_300, ioc=288,
        )
        first = self.adapter.ingest(**args)
        self.assertEqual(first["mode"], "receive-only")
        self.assertFalse(first["transmit_enabled"])
        self.assertEqual(first["image_height"], 2)
        self.assertEqual(first["revision"], 1)
        self.assertEqual(first["publisher"], "terrestrial-rx:kph-8073")
        second = self.adapter.ingest(**args)
        self.assertEqual(second["revision"], 2)
        self.assertEqual(first["resource_rid"], second["resource_rid"])
        self.assertNotEqual(first["content_cid"], "")

    def test_incomplete_capture_is_not_published(self):
        wav = _make_wav([[0.0] * 80], include_stop=False)
        name = "lweb://fax.la.local/noaa/incomplete.pgm"
        with self.assertRaises(WefaxDecodeError):
            self.adapter.ingest(
                wav_bytes=wav, received_at_ms=350_000, resource_name=name,
                source_id="kph-8073", station="NOAA Point Reyes", ioc=288,
            )
        self.assertNotIn(self.resources.rid_for(name), self.resources.manifests)

    def test_bad_input_and_untrusted_source_label_rejected(self):
        base = dict(
            received_at_ms=1, resource_name="lweb://fax.la.local/test.pgm",
            station="NOAA Point Reyes",
        )
        with self.assertRaises(ValueError):
            self.adapter.ingest(wav_bytes=b"not wav", source_id="receiver-1", **base)
        with self.assertRaises(ValueError):
            self.adapter.ingest(wav_bytes=b"not wav", source_id="receiver/1", **base)
        with self.assertRaises(ValueError):
            self.adapter.ingest(
                wav_bytes=b"not wav", source_id="receiver-1",
                assigned_frequency_hz=float("nan"), **base,
            )

    def test_signed_namespace_uses_injected_signer(self):
        resources = LWebResourceEngine()
        resources.register_namespace(
            "fax.la.local",
            verifier=lambda manifest: manifest.signature == b"trusted-test-signature",
        )
        adapter = TerrestrialWefaxAdapter(
            resources,
            signer=lambda unsigned_manifest: b"trusted-test-signature",
        )
        receipt = adapter.ingest(
            wav_bytes=_make_wav([[0.0] * 80, [255.0] * 80]),
            received_at_ms=350_000,
            resource_name="lweb://fax.la.local/noaa/signed.pgm",
            source_id="kph-8073",
            station="NOAA Point Reyes",
            ioc=288,
        )
        self.assertEqual(receipt["revision"], 1)
        rid = resources.rid_for("lweb://fax.la.local/noaa/signed.pgm")
        self.assertEqual(resources.manifests[rid][-1].signature, b"trusted-test-signature")

    def test_signed_namespace_without_signer_fails_closed(self):
        resources = LWebResourceEngine()
        resources.register_namespace(
            "fax.la.local",
            verifier=lambda manifest: manifest.signature == b"trusted-test-signature",
        )
        adapter = TerrestrialWefaxAdapter(resources)
        name = "lweb://fax.la.local/noaa/unsigned-rejected.pgm"
        with self.assertRaises(ValueError):
            adapter.ingest(
                wav_bytes=_make_wav([[0.0] * 80, [255.0] * 80]),
                received_at_ms=350_000,
                resource_name=name,
                source_id="kph-8073",
                station="NOAA Point Reyes",
                ioc=288,
            )
        self.assertNotIn(resources.rid_for(name), resources.manifests)

    def test_resource_engine_namespace_is_required(self):
        resources = LWebResourceEngine()
        adapter = TerrestrialWefaxAdapter(resources)
        with self.assertRaises(ValueError):
            adapter.ingest(
                wav_bytes=_make_wav([[0.0] * 80, [255.0] * 80]),
                received_at_ms=350_000,
                resource_name="lweb://fax.la.local/unregistered.pgm",
                source_id="kph-8073", station="NOAA Point Reyes", ioc=288,
            )


if __name__ == "__main__":
    unittest.main(verbosity=2)
