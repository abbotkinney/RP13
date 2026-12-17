import socket
import tempfile
import unittest
from pathlib import Path
from audio_fsk_transport import crc16_ccitt, demodulate_pcm, envelope, modulate_pcm
from audio_fsk_bridge import forward_frame
from generate_wav_fixtures import generate_fixtures

class AudioFskTests(unittest.TestCase):
    def test_crc_check_value(self):
        self.assertEqual(crc16_ccitt(b"123456789"), 0x29B1)

    def test_envelope_preserves_exact_13_byte_frame(self):
        frame = bytes.fromhex("010001000fdeadbeef00000e10")
        packet = envelope(frame)
        self.assertEqual(packet[:10], bytes([0x55] * 8) + bytes.fromhex("D391"))
        self.assertEqual(packet[10:23], frame)
        self.assertEqual(len(packet), 25)

    def test_pcm_round_trip(self):
        frame = bytes.fromhex("230007010256454e4943450000")
        self.assertEqual(demodulate_pcm(modulate_pcm(frame)), frame)

    def test_fixture_generator_creates_self_hydrating_hello_and_fax_wavs(self):
        with tempfile.TemporaryDirectory() as tmp:
            anchors = Path(tmp) / "anchors.bin"
            anchors.write_bytes(bytes.fromhex("1442c1c0b9e4e000"))
            paths = generate_fixtures(anchors, Path(tmp) / "wav", node_id=7)
            self.assertEqual(len(paths), 3)
            hello = __import__("rp13_codec").decode(__import__("audio_fsk_transport").read_wav(paths[0]))
            self.assertEqual(hello["caps_mask"], 0x0006)
            self.assertEqual(__import__("audio_fsk_transport").read_wav(paths[1])[0], 0x12)
            self.assertEqual(__import__("audio_fsk_transport").read_wav(paths[2])[0], 0x12)

    def test_udp_bridge_uses_validated_frame_and_configurable_source_port(self):
        receiver = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        receiver.bind(("127.0.0.1", 0))
        receiver.settimeout(1)
        frame = bytes.fromhex("230007010256454e4943450000")
        sent = forward_frame(
            frame,
            destination_port=receiver.getsockname()[1],
            source_port=0,
        )
        received, _addr = receiver.recvfrom(64)
        receiver.close()
        self.assertEqual(sent, 13)
        self.assertEqual(received, frame)

    def test_pcm_round_trip_with_leading_sample_offset(self):
        frame = bytes.fromhex("230007010256454e4943450000")
        pcm = modulate_pcm(frame)
        for offset in (1, 7, 19, 39):
            with self.subTest(offset=offset):
                self.assertEqual(demodulate_pcm(bytes(offset * 2) + pcm), frame)

if __name__ == "__main__":
    unittest.main()
