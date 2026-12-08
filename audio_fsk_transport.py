"""Experimental audio BFSK carrier for one RP-13 frame per audio burst.

Transport envelope: 8 x 0x55 preamble, sync 0xD391, 13-byte RP-13 frame,
CRC-16/CCITT-FALSE over the 13-byte frame. The envelope is transport framing;
it does not alter the RP-13 13-byte wire contract. Decoder expects symbol timing
and burst start alignment (no acoustic clock recovery in this prototype).
"""
from __future__ import annotations
import math
import struct
import wave
from pathlib import Path

SAMPLE_RATE = 48_000
SYMBOL_RATE = 1_200
SAMPLES_PER_SYMBOL = SAMPLE_RATE // SYMBOL_RATE
MARK_HZ = 1_200
SPACE_HZ = 2_200
PREAMBLE = bytes([0x55] * 8)
SYNC = bytes.fromhex("D391")
FRAME_BYTES = 13
CRC_BYTES = 2


def crc16_ccitt(data: bytes) -> int:
    crc = 0xFFFF
    for byte in data:
        crc ^= byte << 8
        for _ in range(8):
            crc = ((crc << 1) ^ 0x1021) & 0xFFFF if crc & 0x8000 else (crc << 1) & 0xFFFF
    return crc


def envelope(frame: bytes) -> bytes:
    if not isinstance(frame, bytes) or len(frame) != FRAME_BYTES:
        raise ValueError("audio FSK carries exactly one 13-byte RP-13 frame")
    return PREAMBLE + SYNC + frame + crc16_ccitt(frame).to_bytes(2, "big")


def _bits(data: bytes):
    for byte in data:
        for shift in range(7, -1, -1):
            yield (byte >> shift) & 1


def modulate_pcm(frame: bytes, amplitude: int = 12_000) -> bytes:
    """Return mono signed-16-bit little-endian PCM for a BFSK burst."""
    if not 1 <= amplitude <= 32767:
        raise ValueError("amplitude must be in 1..32767")
    samples = bytearray()
    phase = 0.0
    for bit in _bits(envelope(frame)):
        frequency = MARK_HZ if bit else SPACE_HZ
        step = 2.0 * math.pi * frequency / SAMPLE_RATE
        for _ in range(SAMPLES_PER_SYMBOL):
            value = int(amplitude * math.sin(phase))
            samples.extend(struct.pack("<h", value))
            phase += step
            if phase >= 2.0 * math.pi:
                phase -= 2.0 * math.pi
    return bytes(samples)


def write_wav(path: str | Path, frame: bytes, amplitude: int = 12_000) -> None:
    pcm = modulate_pcm(frame, amplitude)
    with wave.open(str(path), "wb") as out:
        out.setnchannels(1)
        out.setsampwidth(2)
        out.setframerate(SAMPLE_RATE)
        out.writeframes(pcm)


def _tone_energy(samples, frequency: int) -> float:
    # Goertzel recurrence at the target frequency.
    omega = 2.0 * math.pi * frequency / SAMPLE_RATE
    coeff = 2.0 * math.cos(omega)
    q1 = q2 = 0.0
    for sample in samples:
        q0 = sample + coeff * q1 - q2
        q2, q1 = q1, q0
    return q1*q1 + q2*q2 - coeff*q1*q2


def demodulate_pcm(pcm: bytes) -> bytes:
    """Decode a clean, symbol-aligned mono S16LE burst; validate sync and CRC."""
    if len(pcm) % 2:
        raise ValueError("PCM byte count must be even")
    samples = struct.unpack("<" + "h" * (len(pcm) // 2), pcm)
    total_bits = len(envelope(bytes(FRAME_BYTES))) * 8
    required = total_bits * SAMPLES_PER_SYMBOL
    if len(samples) < required:
        raise ValueError("audio burst is truncated")
    decoded = bytearray()
    for bit_index in range(total_bits):
        start = bit_index * SAMPLES_PER_SYMBOL
        window = samples[start:start + SAMPLES_PER_SYMBOL]
        bit = 1 if _tone_energy(window, MARK_HZ) > _tone_energy(window, SPACE_HZ) else 0
        if bit_index % 8 == 0:
            decoded.append(0)
        decoded[-1] = ((decoded[-1] << 1) | bit) & 0xFF
    raw = bytes(decoded)
    expected_prefix = PREAMBLE + SYNC
    if raw[:len(expected_prefix)] != expected_prefix:
        raise ValueError("audio preamble/sync not found at burst start")
    frame_start = len(expected_prefix)
    frame = raw[frame_start:frame_start + FRAME_BYTES]
    received_crc = int.from_bytes(raw[frame_start + FRAME_BYTES:frame_start + FRAME_BYTES + 2], "big")
    if len(frame) != FRAME_BYTES or crc16_ccitt(frame) != received_crc:
        raise ValueError("audio FSK CRC mismatch")
    return frame


def read_wav(path: str | Path) -> bytes:
    with wave.open(str(path), "rb") as src:
        if src.getnchannels() != 1 or src.getsampwidth() != 2 or src.getframerate() != SAMPLE_RATE:
            raise ValueError("expected mono 16-bit PCM WAV at 48 kHz")
        return demodulate_pcm(src.readframes(src.getnframes()))
