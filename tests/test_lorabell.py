import io
import struct
import unittest
import wave

import rp13_codec as codec
from audio_fsk_transport import SAMPLE_RATE, modulate_pcm
from lorabell import (
    _pcm_to_wav,
    _read_wav_blob,
    apply_diagnostic_frames,
    build_diagnostic_framebuffer,
    build_roger_beep_wav,
    build_telemetry_frames,
    decode_pcm,
    detect_knock_pcm,
    generate_knock_pcm,
    render_ascii_preview,
)


def wav_with_pcm(pcm, rate=SAMPLE_RATE):
    out = io.BytesIO()
    with wave.open(out, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(rate)
        wf.writeframes(pcm)
    return out.getvalue()


class LoraBellTests(unittest.TestCase):
    def test_knock_is_a_dual_tone_and_detects(self):
        pcm = generate_knock_pcm(250)
        self.assertEqual(len(pcm), SAMPLE_RATE // 4 * 2)
        self.assertTrue(detect_knock_pcm(pcm))
        self.assertFalse(detect_knock_pcm(bytes(len(pcm))))

    def test_telemetry_frames_use_canonical_13_byte_codec_and_caps(self):
        anchors = bytes.fromhex("1442c1c0b9e4e000")
        frames, framebuffer = build_telemetry_frames(
            node_id=42, dx=0, dy=0, temp_f=72, anchors_bin=anchors
        )
        self.assertGreater(len(frames), 2)
        self.assertTrue(all(len(frame) == 13 for frame in frames))
        hello = codec.decode(frames[0])
        self.assertEqual(hello["opcode"], codec.OP_HELLO)
        self.assertEqual(hello["caps_mask"], codec.CAP_TABLE | codec.CAP_FAX)
        self.assertEqual(codec.decode(frames[1])["opcode"], codec.OP_TABLE_PTR)
        self.assertEqual(len(framebuffer), 600)
        self.assertTrue(any(framebuffer))

    def test_wav_voice_chirp_and_data_round_trip(self):
        anchors = bytes.fromhex("1442c1c0b9e4e000")
        blob, expected = build_roger_beep_wav(
            voice_wav=None, node_id=42, dx=0, dy=0,
            temp_f=72, anchors_bin=anchors,
        )
        pcm = _read_wav_blob(blob)
        knock, actual = decode_pcm(pcm)
        self.assertTrue(knock)
        self.assertEqual(actual, expected)
        fb, decoded = apply_diagnostic_frames(actual)
        self.assertIsNotNone(fb)
        self.assertEqual(fb, build_diagnostic_framebuffer(72))
        self.assertEqual(decoded[0]["node_id"], 42)

    def test_capture_with_leading_sample_offset(self):
        frame = codec.pack_hello(7, codec.CAP_TABLE | codec.CAP_FAX, 0x12345678, 1)
        pcm = bytes(123 * 2) + modulate_pcm(frame) + bytes(SAMPLE_RATE // 10 * 2)
        knock, frames = decode_pcm(pcm)
        self.assertFalse(knock)
        self.assertEqual(frames, [frame])

    def test_malformed_and_wrong_format_wavs_are_rejected(self):
        with self.assertRaises(ValueError):
            _read_wav_blob(b"not a wav")
        wrong_rate = wav_with_pcm(bytes(2000), rate=44100)
        with self.assertRaisesRegex(ValueError, "48000 Hz"):
            _read_wav_blob(wrong_rate)
        truncated = _pcm_to_wav(bytes(4000))[:-8]
        with self.assertRaises(ValueError):
            _read_wav_blob(truncated)

    def test_no_data_is_a_clean_empty_result(self):
        knock, frames = decode_pcm(bytes(SAMPLE_RATE * 2))
        self.assertFalse(knock)
        self.assertEqual(frames, [])

    def test_ascii_preview_uses_msb_first_row_major_pixels(self):
        fb = bytearray(600)
        fb[0] = 0x80
        preview = render_ascii_preview(bytes(fb)).splitlines()
        self.assertEqual(preview[0][0], "█")
        self.assertEqual(preview[0][1], "·")
        with self.assertRaises(ValueError):
            render_ascii_preview(bytes(599))

    def test_temperature_display_is_not_unbounded(self):
        with self.assertRaises(ValueError):
            build_diagnostic_framebuffer(float("nan"))
        with self.assertRaises(ValueError):
            build_diagnostic_framebuffer(1000)


if __name__ == "__main__":
    unittest.main()
