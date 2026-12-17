import math
import random
import struct
import unittest

from wefax_modem import (
    WefaxDecodeError,
    decode_pcm,
    fm_discriminator,
    find_phasing_end,
)


def _segment(values, sample_rate, duration_s):
    return values * int(sample_rate * duration_s)


def _test_signal(rows, sample_rate=8000, lpm=120, ioc=288, phasing_lines=60):
    period = int(sample_rate * 60 / lpm)
    marker = int(sample_rate * 0.025)
    image_samples = period - marker
    gray = []
    # IOC selection/start signal: 300 Hz alternating black/white.
    for i in range(sample_rate * 5):
        gray.append(255.0 if int(i * 300 / sample_rate * 2) & 1 else 0.0)
    # Standard 25 ms white / remainder black phasing lines.
    for _ in range(phasing_lines):
        gray.extend([255.0] * marker)
        gray.extend([0.0] * (period - marker))
    # Image rows: line marker followed by a horizontally interpolated grayscale row.
    for row in rows:
        gray.extend([255.0] * marker)
        for i in range(image_samples):
            x = i * (len(row) - 1) / max(1, image_samples - 1)
            left = int(x)
            right = min(len(row) - 1, left + 1)
            f = x - left
            gray.append(row[left] * (1 - f) + row[right] * f)
    # 450 Hz stop signal and the following black tail.
    for i in range(sample_rate * 5):
        gray.append(255.0 if int(i * 450 / sample_rate * 2) & 1 else 0.0)
    gray.extend([0.0] * (sample_rate * 2))
    phase = 0.0
    pcm = bytearray()
    for value in gray:
        frequency = 1500.0 + value * 800.0 / 255.0
        phase += 2 * math.pi * frequency / sample_rate
        if phase >= 2 * math.pi:
            phase -= 2 * math.pi
        sample = int(12000 * math.sin(phase))
        pcm.extend(struct.pack("<h", sample))
    return bytes(pcm)


class WefaxModemTests(unittest.TestCase):
    def test_discriminator_maps_black_and_white_audio(self):
        for frequency, expected in ((1500, 0), (2300, 255)):
            phase = 0.0
            pcm = bytearray()
            for _ in range(8000):
                phase += 2 * math.pi * frequency / 8000
                pcm.extend(struct.pack("<h", int(12000 * math.sin(phase))))
            gray = fm_discriminator(bytes(pcm), 8000)
            measured = sum(gray[2000:]) / len(gray[2000:])
            self.assertAlmostEqual(measured, expected, delta=18)

    def test_phasing_acquisition_and_image_reconstruction(self):
        rows = [
            [0.0] * 80,
            [255.0] * 80,
            [float(round(i * 255 / 79)) for i in range(80)],
        ]
        pcm = _test_signal(rows)
        image = decode_pcm(pcm, 8000, ioc=288, phasing_lines=60)
        self.assertEqual(image.width, round(288 * math.pi * 96 / 25.4))
        self.assertEqual(image.height, 3)
        first = image.pixels[:image.width]
        second = image.pixels[image.width:2 * image.width]
        self.assertLess(sum(first) / len(first), 25)
        self.assertGreater(sum(second) / len(second), 230)
        self.assertTrue(image.to_pgm().startswith(b"P5\n"))

    def test_sample_offset_and_additive_noise(self):
        rows = [[0.0] * 80, [255.0] * 80]
        clean = _test_signal(rows)
        rng = random.Random(19)
        noisy = bytearray(bytes(137 * 2))
        for (sample,) in struct.iter_unpack("<h", clean):
            value = max(-32768, min(32767, sample + rng.randint(-500, 500)))
            noisy.extend(struct.pack("<h", value))
        image = decode_pcm(bytes(noisy), 8000, ioc=288, phasing_lines=60)
        self.assertEqual(image.height, 2)
        self.assertLess(sum(image.pixels[:image.width]) / image.width, 40)
        white = image.pixels[image.width:2 * image.width]
        self.assertGreater(sum(white) / image.width, 215)

    def test_missing_phasing_is_rejected(self):
        with self.assertRaises(WefaxDecodeError):
            decode_pcm(bytes(8000 * 2), 8000, ioc=288)

    def test_invalid_profile_is_rejected(self):
        with self.assertRaises(ValueError):
            decode_pcm(bytes(8000), 8000, ioc=123)
        with self.assertRaises(ValueError):
            decode_pcm(bytes(8000), 8000, lpm=77)


if __name__ == "__main__":
    unittest.main()
