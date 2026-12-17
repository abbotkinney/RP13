#!/usr/bin/env python3
"""LoraBell: acoustic wake signaling and RP13 audio-FSK diagnostics.

RP13 remains the canonical 13-byte protocol. Audio-FSK adds transport framing
(preamble, sync and CRC); the supervisory dual tone is a local wake signal,
never an identity or authorization mechanism.
"""
from __future__ import annotations

import argparse
import io
import math
import struct
import wave
from pathlib import Path

import rp13_codec as codec
from audio_fsk_transport import SAMPLE_RATE, demodulate_pcm, modulate_pcm

KNOCK_TONES = (2600, 1850)
KNOCK_MS = 250
BURST_SILENCE_MS = 100
FRAME_SAMPLES = 25 * 8 * (SAMPLE_RATE // 1200)
FB_WIDTH = 80
FB_HEIGHT = 60
FB_BYTES = 600


def _pcm_to_wav(pcm: bytes) -> bytes:
    out = io.BytesIO()
    with wave.open(out, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(SAMPLE_RATE)
        wf.writeframes(pcm)
    return out.getvalue()


def _read_wav_blob(blob: bytes) -> bytes:
    try:
        with wave.open(io.BytesIO(blob), "rb") as wf:
            if (wf.getnchannels() != 1 or wf.getsampwidth() != 2
                    or wf.getframerate() != SAMPLE_RATE
                    or wf.getcomptype() != "NONE"):
                raise ValueError("expected uncompressed mono signed-16-bit PCM WAV at 48000 Hz")
            pcm = wf.readframes(wf.getnframes())
            if len(pcm) != wf.getnframes() * 2:
                raise ValueError("truncated WAV sample data")
            if not pcm:
                raise ValueError("WAV contains no audio samples")
            return pcm
    except (wave.Error, EOFError, struct.error) as exc:
        raise ValueError(f"invalid or truncated WAV: {exc}") from exc


def read_wav(path: str | Path) -> bytes:
    return _read_wav_blob(Path(path).read_bytes())


def generate_knock_pcm(duration_ms: int = KNOCK_MS, amplitude: int = 7000) -> bytes:
    """Generate the proposed 2600+1850 Hz local supervisory test pattern."""
    if not 40 <= duration_ms <= 2000:
        raise ValueError("knock duration must be 40..2000 ms")
    if not 1 <= amplitude <= 12000:
        raise ValueError("amplitude must be 1..12000")
    count = SAMPLE_RATE * duration_ms // 1000
    pcm = bytearray()
    for i in range(count):
        t = i / SAMPLE_RATE
        sample = amplitude * 0.5 * (
            math.sin(2 * math.pi * KNOCK_TONES[0] * t)
            + math.sin(2 * math.pi * KNOCK_TONES[1] * t)
        )
        pcm.extend(struct.pack("<h", int(sample)))
    return bytes(pcm)


def _goertzel_energy(samples: tuple[int, ...] | list[int], frequency: int) -> float:
    omega = 2.0 * math.pi * frequency / SAMPLE_RATE
    coeff = 2.0 * math.cos(omega)
    q1 = q2 = 0.0
    for sample in samples:
        q0 = sample + coeff * q1 - q2
        q2, q1 = q1, q0
    return max(0.0, q1*q1 + q2*q2 - coeff*q1*q2)


def detect_knock_pcm(pcm: bytes) -> bool:
    """Detect both supervisory tones in an 80 ms window; no actions are authorized."""
    if len(pcm) < 2 or len(pcm) % 2:
        return False
    samples = struct.unpack("<" + "h" * (len(pcm) // 2), pcm)
    window = SAMPLE_RATE * 80 // 1000
    hop = SAMPLE_RATE * 20 // 1000
    if len(samples) < window:
        return False
    for start in range(0, len(samples) - window + 1, hop):
        part = samples[start:start + window]
        e1 = _goertzel_energy(part, KNOCK_TONES[0]) / (window * window)
        e2 = _goertzel_energy(part, KNOCK_TONES[1]) / (window * window)
        if e1 > 180_000 and e2 > 180_000:
            return True
    return False


def _set_pixel(fb: bytearray, x: int, y: int) -> None:
    if 0 <= x < FB_WIDTH and 0 <= y < FB_HEIGHT:
        fb[y * 10 + (x >> 3)] |= 1 << (7 - (x & 7))


_FONT = {
    "0": ("111", "101", "101", "101", "111"),
    "1": ("010", "110", "010", "010", "111"),
    "2": ("111", "001", "111", "100", "111"),
    "3": ("111", "001", "111", "001", "111"),
    "4": ("101", "101", "111", "001", "001"),
    "5": ("111", "100", "111", "001", "111"),
    "6": ("111", "100", "111", "101", "111"),
    "7": ("111", "001", "010", "010", "010"),
    "8": ("111", "101", "111", "101", "111"),
    "9": ("111", "101", "111", "001", "111"),
    "F": ("111", "100", "110", "100", "100"),
    "L": ("100", "100", "100", "100", "111"),
    "W": ("101", "101", "101", "111", "101"),
    "E": ("111", "100", "110", "100", "111"),
    "B": ("110", "101", "110", "101", "110"),
    "-": ("000", "000", "111", "000", "000"),
    ".": ("000", "000", "000", "000", "010"),
}


def build_diagnostic_framebuffer(temp_f: float) -> bytes:
    """Build a deterministic local 80x60 1bpp test card, not a sensor claim."""
    if not math.isfinite(temp_f) or not -99 <= temp_f <= 999:
        raise ValueError("temperature display value must be finite and within -99..999")
    fb = bytearray(FB_BYTES)
    # Thin border makes row order and MSB-first packing visually testable.
    for x in range(FB_WIDTH):
        _set_pixel(fb, x, 2)
        _set_pixel(fb, x, 57)
    for y in range(2, 58):
        _set_pixel(fb, 2, y)
        _set_pixel(fb, 77, y)

    def draw_text(text: str, x: int, y: int, scale: int = 2) -> None:
        cursor = x
        for char in text:
            glyph = _FONT.get(char)
            if glyph:
                for gy, row in enumerate(glyph):
                    for gx, bit in enumerate(row):
                        if bit == "1":
                            for sy in range(scale):
                                for sx in range(scale):
                                    _set_pixel(fb, cursor + gx*scale + sx, y + gy*scale + sy)
            cursor += 4 * scale

    draw_text("LWEB", 8, 12)
    draw_text(f"{temp_f:g}F", 8, 34)
    return bytes(fb)


def _default_anchors() -> bytes:
    """Use the repository's canonical generated LA grid, not guessed coordinates."""
    from gen_anchors import MAX_LAT, MAX_LON, MIN_LAT, MIN_LON, build_anchor_grid
    anchors, _dlat, _dlon, _cols, _rows = build_anchor_grid(
        MIN_LAT, MAX_LAT, MIN_LON, MAX_LON
    )
    return codec.pack_table(anchors)


def _load_anchors(path: str | None) -> bytes:
    raw = Path(path).read_bytes() if path else _default_anchors()
    if not raw or len(raw) % 8:
        raise ValueError("anchors must contain one or more 8-byte big-endian E7 records")
    return raw


def build_telemetry_frames(
    *, node_id: int, dx: int, dy: int, temp_f: float, anchors_bin: bytes
) -> tuple[list[bytes], bytes]:
    if not 1 <= node_id <= 0xFFFE:
        raise ValueError("node ID must be in 1..65534")
    if not anchors_bin or len(anchors_bin) % 8:
        raise ValueError("invalid anchors table")
    fb = build_diagnostic_framebuffer(temp_f)
    frames = [
        codec.pack_hello(
            node_id=node_id,
            caps_mask=codec.CAP_TABLE | codec.CAP_FAX,
            table_hash=codec.anchors_crc32(anchors_bin),
            uptime_s=0,
        ),
        codec.pack_table_ptr(anchor_idx=0, dx=dx, dy=dy, state_id=1),
    ]
    # Blank baseline is installed by the admitted FAX-capable HELLO.
    for row in range(FB_HEIGHT):
        mask = fb[row * 10:(row + 1) * 10]
        if any(mask):
            frames.append(codec.pack_fax_delta(row, mask))
    return frames, fb


def _silence(ms: int = BURST_SILENCE_MS) -> bytes:
    return bytes(SAMPLE_RATE * ms // 1000 * 2)


def _synth_demo_voice(duration_ms: int = 750) -> bytes:
    """Synthetic cadence for transport tests only; it is not speech."""
    count = SAMPLE_RATE * duration_ms // 1000
    pcm = bytearray()
    for i in range(count):
        t = i / SAMPLE_RATE
        envelope = max(0.0, math.sin(2 * math.pi * 3.7 * t)) * 0.32
        voice = (0.6 * math.sin(2 * math.pi * 145 * t)
                 + 0.3 * math.sin(2 * math.pi * 440 * t)
                 + 0.1 * math.sin(2 * math.pi * 880 * t))
        pcm.extend(struct.pack("<h", int(max(-1, min(1, envelope * voice)) * 32767)))
    return bytes(pcm)


def build_roger_beep_wav(
    *, voice_wav: bytes | None, node_id: int, dx: int, dy: int,
    temp_f: float, anchors_bin: bytes,
) -> tuple[bytes, list[bytes]]:
    voice = _read_wav_blob(voice_wav) if voice_wav is not None else _synth_demo_voice()
    frames, _fb = build_telemetry_frames(
        node_id=node_id, dx=dx, dy=dy, temp_f=temp_f, anchors_bin=anchors_bin
    )
    parts = [voice, _silence(150), generate_knock_pcm(140), _silence()]
    for frame in frames:
        parts.extend((modulate_pcm(frame), _silence()))
    return _pcm_to_wav(b"".join(parts)), frames


def _active_regions(pcm: bytes) -> list[tuple[int, int]]:
    """Find coarse non-silent regions; CRC/sync remains the actual frame validator."""
    samples = struct.unpack("<" + "h" * (len(pcm) // 2), pcm)
    block = SAMPLE_RATE // 100  # 10 ms
    active = []
    for start in range(0, len(samples), block):
        part = samples[start:start + block]
        if not part:
            continue
        rms2 = sum(s*s for s in part) / len(part)
        active.append(rms2 > 180*180)
    regions = []
    i = 0
    while i < len(active):
        if not active[i]:
            i += 1
            continue
        first = i
        last = i
        quiet = 0
        i += 1
        while i < len(active):
            if active[i]:
                last = i
                quiet = 0
            else:
                quiet += 1
                if quiet >= 4:
                    break
            i += 1
        regions.append((first * block * 2, (last + 1) * block * 2))
    return regions


def decode_pcm(pcm: bytes) -> tuple[bool, list[bytes]]:
    """Detect a knock and recover CRC-checked RP13 frames from separated bursts."""
    has_knock = detect_knock_pcm(pcm)
    frames: list[bytes] = []
    burst_bytes = FRAME_SAMPLES * 2
    for start, end in _active_regions(pcm):
        # The wake tone and voice are not RP13 data. Search only plausible burst spans.
        if end - start < burst_bytes:
            continue
        region = pcm[start:end]
        # Region boundaries are coarse (10 ms). Search up to one block in
        # byte-aligned sample steps; the transport demodulator then refines
        # symbol phase over its 0..39 sample acquisition range.
        found_at = None
        max_lead = min((SAMPLE_RATE // 100) * 2, max(1, len(region) - burst_bytes + 1))
        for lead in range(0, max_lead, 2):
            candidate = region[lead:lead + burst_bytes]
            try:
                frame = demodulate_pcm(candidate)
            except ValueError:
                continue
            frames.append(frame)
            found_at = lead
            break
        if found_at is not None:
            continue
    return has_knock, frames


def render_ascii_preview(fb: bytes) -> str:
    if len(fb) != FB_BYTES:
        raise ValueError("framebuffer must be exactly 600 bytes")
    lines = []
    for y in range(0, FB_HEIGHT, 2):
        row = []
        for x in range(0, FB_WIDTH, 2):
            bit = (fb[y * 10 + (x >> 3)] >> (7 - (x & 7))) & 1
            row.append("█" if bit else "·")
        lines.append("".join(row))
    return "\n".join(lines)


def apply_diagnostic_frames(frames: list[bytes]) -> tuple[bytes | None, list[dict]]:
    """Reconstruct only after an in-band HELLO advertises TABLE+FAX."""
    peer_id = None
    fax_enabled = False
    fb = bytearray(FB_BYTES)
    decoded = []
    for frame in frames:
        item = codec.decode(frame, strict=True)
        decoded.append(item)
        if item["opcode"] == codec.OP_HELLO:
            peer_id = item["node_id"]
            fax_enabled = bool(item["caps_mask"] & codec.CAP_FAX)
        elif item["opcode"] == codec.OP_FAX_DELTA:
            if peer_id is None or not fax_enabled:
                continue
            row = item["row_y"]
            if row >= FB_HEIGHT or len(item["xor_mask"]) != 10:
                continue
            start = row * 10
            for i, value in enumerate(item["xor_mask"]):
                fb[start + i] ^= value
    return (bytes(fb) if peer_id is not None and fax_enabled else None), decoded


def main() -> None:
    parser = argparse.ArgumentParser(prog="lorabell", description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)

    knock = sub.add_parser("knock", help="Generate the 2600+1850 Hz local supervisory WAV")
    knock.add_argument("-o", "--out", type=Path, default=Path("lorabell-knock.wav"))
    knock.add_argument("--ms", type=int, default=KNOCK_MS)

    roger = sub.add_parser("roger-beep", help="Append attention chirp and RP13 audio-FSK telemetry")
    roger.add_argument("-i", "--in-wav", type=Path, help="Optional 48 kHz mono S16LE voice WAV")
    roger.add_argument("-o", "--out", type=Path, default=Path("lorabell-telemetry.wav"))
    roger.add_argument("--anchors", help="Canonical anchors.bin; defaults to generated repository LA grid")
    roger.add_argument("--node-id", type=int, default=42)
    roger.add_argument("--dx", type=int, default=0, help="TABLE_PTR signed E7 longitude offset")
    roger.add_argument("--dy", type=int, default=0, help="TABLE_PTR signed E7 latitude offset")
    roger.add_argument("--temp", type=float, default=72.0, help="Diagnostic-card display value; not a sensor reading")

    dec = sub.add_parser("decode", help="Detect local knock and recover separated RP13 audio-FSK bursts")
    dec.add_argument("wav", type=Path)

    fax = sub.add_parser("wefax-decode", help="Decode continuous HF WEFAX image audio to PGM")
    fax.add_argument("wav", type=Path)
    fax.add_argument("-o", "--out", type=Path, default=Path("wefax-image.pgm"))
    fax.add_argument("--lpm", type=int, default=120, choices=(60, 90, 100, 120, 180, 240))
    fax.add_argument("--ioc", type=int, default=576, choices=(288, 576))
    fax.add_argument("--phasing-lines", type=int, default=60)
    fax.add_argument("--max-lines", type=int, default=2500)

    args = parser.parse_args()
    if args.command == "knock":
        args.out.write_bytes(_pcm_to_wav(generate_knock_pcm(args.ms)))
        print(f"Wrote {args.out}: 48 kHz mono PCM, tones 2600+1850 Hz.")
    elif args.command == "roger-beep":
        anchors = _load_anchors(args.anchors)
        voice = args.in_wav.read_bytes() if args.in_wav else None
        wav_blob, frames = build_roger_beep_wav(
            voice_wav=voice, node_id=args.node_id, dx=args.dx, dy=args.dy,
            temp_f=args.temp, anchors_bin=anchors,
        )
        args.out.write_bytes(wav_blob)
        print(f"Wrote {args.out}: 140 ms attention chirp + {len(frames)} RP13 audio-FSK frames.")
    elif args.command == "wefax-decode":
        from wefax_modem import decode_wav
        image = decode_wav(
            args.wav, lpm=args.lpm, ioc=args.ioc,
            phasing_lines=args.phasing_lines, max_lines=args.max_lines,
        )
        args.out.write_bytes(image.to_pgm())
        print(f"Wrote {args.out}: {image.width}x{image.height} IOC {image.ioc} at {image.lpm} LPM.")
    else:
        pcm = read_wav(args.wav)
        has_knock, frames = decode_pcm(pcm)
        print(f"2600+1850 Hz supervisory pattern: {'detected' if has_knock else 'not detected'}")
        print(f"CRC-validated RP13 frames: {len(frames)}")
        fb, decoded = apply_diagnostic_frames(frames)
        for index, item in enumerate(decoded, 1):
            print(f"#{index}: opcode=0x{item['opcode']:02x}")
        if fb is not None:
            print("80x60 local diagnostic framebuffer (MSB-first, row-major):")
            print(render_ascii_preview(fb))
        elif frames:
            print("No admitted FAX baseline in this capture; preview withheld.")
        else:
            print("No valid RP13 audio-FSK data bursts found.")


if __name__ == "__main__":
    main()
