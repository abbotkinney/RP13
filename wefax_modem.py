"""Pure-Python HF WEFAX/Radiofax receiver.

A continuous-image modem, separate from RP13 packet audio transport. Supports
monochrome IOC 576/288, 8/48 kHz PCM, configurable line rate, phasing recovery,
clock estimation, stop-tone detection and PGM image output.
"""
from __future__ import annotations

from dataclasses import dataclass
import math
import struct
import wave
from pathlib import Path

BLACK_HZ = 1500.0
WHITE_HZ = 2300.0
CENTER_HZ = 1900.0
SUPPORTED_SAMPLE_RATES = (8000, 48000)
SUPPORTED_LPM = (60, 90, 100, 120, 180, 240)
SUPPORTED_IOC = (288, 576)


class WefaxDecodeError(ValueError):
    """Raised when a valid WEFAX phasing/image sequence cannot be acquired."""


@dataclass(frozen=True)
class WefaxImage:
    width: int
    height: int
    ioc: int
    lpm: int
    sample_rate: int
    pixels: bytes

    def to_pgm(self) -> bytes:
        if len(self.pixels) != self.width * self.height:
            raise ValueError("image pixel buffer does not match dimensions")
        return f"P5\n{self.width} {self.height}\n255\n".encode("ascii") + self.pixels


def read_wav(path: str | Path) -> tuple[bytes, int]:
    """Read uncompressed mono signed-16-bit PCM WAV at 8 or 48 kHz."""
    try:
        with wave.open(str(path), "rb") as src:
            rate = src.getframerate()
            if (src.getnchannels() != 1 or src.getsampwidth() != 2
                    or src.getcomptype() != "NONE" or rate not in SUPPORTED_SAMPLE_RATES):
                raise ValueError("expected uncompressed mono 16-bit PCM WAV at 8000 or 48000 Hz")
            frames = src.getnframes()
            pcm = src.readframes(frames)
            if len(pcm) != frames * 2:
                raise ValueError("truncated WAV sample data")
            if not pcm:
                raise ValueError("WAV contains no samples")
            return pcm, rate
    except (wave.Error, EOFError, struct.error) as exc:
        raise ValueError(f"invalid or truncated WAV: {exc}") from exc


def fm_discriminator(pcm: bytes, sample_rate: int) -> list[float]:
    """Demodulate continuous FM to grayscale: 1500 Hz black, 2300 Hz white."""
    if sample_rate not in SUPPORTED_SAMPLE_RATES:
        raise ValueError("sample rate must be 8000 or 48000 Hz")
    if len(pcm) % 2:
        raise ValueError("PCM byte count must be even")
    if len(pcm) < 4:
        raise ValueError("PCM capture is too short")
    samples = struct.unpack("<" + "h" * (len(pcm) // 2), pcm)
    alpha = math.exp(-2.0 * math.pi * 550.0 / sample_rate)
    inject = 1.0 - alpha
    carrier_step = 2.0 * math.pi * CENTER_HZ / sample_rate
    phase_carrier = 0.0
    i_stage = q_stage = 0.0
    i_lp = q_lp = 0.0
    previous_phase = None
    output: list[float] = []
    scale = sample_rate / (2.0 * math.pi)
    for raw in samples:
        value = raw / 32768.0
        i_mix = value * math.cos(phase_carrier)
        q_mix = -value * math.sin(phase_carrier)
        # Two cascaded low-pass stages reject the image term from real-signal
        # quadrature mixing while retaining the ±400 Hz WEFAX deviation.
        i_stage = alpha * i_stage + inject * i_mix
        q_stage = alpha * q_stage + inject * q_mix
        i_lp = alpha * i_lp + inject * i_stage
        q_lp = alpha * q_lp + inject * q_stage
        phase_carrier += carrier_step
        if phase_carrier >= 2.0 * math.pi:
            phase_carrier -= 2.0 * math.pi
        phase = math.atan2(q_lp, i_lp)
        if previous_phase is None:
            frequency = CENTER_HZ
        else:
            delta = phase - previous_phase
            delta = math.atan2(math.sin(delta), math.cos(delta))
            frequency = CENTER_HZ + delta * scale
        previous_phase = phase
        if math.hypot(i_lp, q_lp) < 0.002:
            output.append(0.0)
        else:
            output.append(max(0.0, min(255.0,
                (frequency - BLACK_HZ) * 255.0 / (WHITE_HZ - BLACK_HZ))))
    return output


def _white_pulses(gray: list[float], sample_rate: int) -> list[tuple[int, int]]:
    min_width = int(sample_rate * 0.008)
    max_width = int(sample_rate * 0.080)
    pulses = []
    start = None
    for index, value in enumerate(gray):
        if value >= 180.0:
            if start is None:
                start = index
        elif start is not None:
            width = index - start
            if min_width <= width <= max_width:
                pulses.append((start, index))
            start = None
    if start is not None:
        width = len(gray) - start
        if min_width <= width <= max_width:
            pulses.append((start, len(gray)))
    return pulses


def _find_phasing_train(
    gray: list[float], sample_rate: int, lpm: int = 120, phasing_lines: int = 60
) -> tuple[int, float]:
    """Return image start and measured line period from the regular phasing train."""
    if lpm not in SUPPORTED_LPM:
        raise ValueError(f"unsupported line rate; choose one of {SUPPORTED_LPM}")
    if not 4 <= phasing_lines <= 120:
        raise ValueError("phasing_lines must be in 4..120")
    nominal = sample_rate * 60.0 / lpm
    tolerance = max(sample_rate * 0.008, nominal * 0.025)
    starts = [p[0] for p in _white_pulses(gray, sample_rate)]
    if len(starts) < phasing_lines:
        raise WefaxDecodeError(
            f"phasing not found: {len(starts)} valid white pulses, need {phasing_lines}"
        )
    for offset in range(len(starts) - phasing_lines + 1):
        train = starts[offset:offset + phasing_lines]
        intervals = [train[i + 1] - train[i] for i in range(len(train) - 1)]
        if all(abs(value - nominal) <= tolerance for value in intervals):
            measured = sum(intervals) / len(intervals)
            return int(round(train[-1] + measured)), measured
    raise WefaxDecodeError(f"no {phasing_lines}-line phasing train at {lpm} LPM")


def find_phasing_end(
    gray: list[float], sample_rate: int, lpm: int = 120, phasing_lines: int = 60
) -> int:
    """Find the next image-line boundary after a regular WEFAX phasing train."""
    return _find_phasing_train(gray, sample_rate, lpm, phasing_lines)[0]


def _goertzel_score(values: list[float], sample_rate: int, frequency: float) -> float:
    omega = 2.0 * math.pi * frequency / sample_rate
    coeff = 2.0 * math.cos(omega)
    q1 = q2 = 0.0
    mean = sum(values) / len(values)
    for value in values:
        q0 = (value - mean) + coeff * q1 - q2
        q2, q1 = q1, q0
    return max(0.0, q1*q1 + q2*q2 - coeff*q1*q2) / (len(values) * len(values))


def find_stop_tone(gray: list[float], sample_rate: int, start: int) -> int | None:
    """Locate sustained 450 Hz stop modulation; require three consecutive windows."""
    window = sample_rate // 2
    consecutive = 0
    for offset in range(max(0, start), len(gray) - window + 1, window):
        score = _goertzel_score(gray[offset:offset + window], sample_rate, 450.0)
        if score >= 1200.0:
            consecutive += 1
            if consecutive >= 3:
                return offset - 2 * window
        else:
            consecutive = 0
    return None


def find_aligned_stop_boundary(
    gray: list[float], sample_rate: int, image_start: int, line_period: float
) -> int | None:
    """Return a stop boundary only when the 450 Hz marker aligns with a scan line."""
    if not math.isfinite(line_period) or line_period <= 0:
        return None
    stop = find_stop_tone(gray, sample_rate, image_start)
    if stop is None:
        return None
    line_count = int(round((stop - image_start) / line_period))
    if line_count < 1:
        return None
    boundary = int(round(image_start + line_count * line_period))
    tolerance = max(int(sample_rate * 0.025), int(line_period * 0.02))
    return boundary if abs(stop - boundary) <= tolerance else None


def _resample_line(line: list[float], width: int) -> bytes:
    if not line:
        raise WefaxDecodeError("empty image scan line")
    if width == 1:
        return bytes((int(max(0, min(255, line[0]))),))
    last = len(line) - 1
    result = bytearray(width)
    for x in range(width):
        position = x * last / (width - 1)
        left = int(position)
        right = min(last, left + 1)
        fraction = position - left
        value = line[left] * (1.0 - fraction) + line[right] * fraction
        result[x] = int(max(0, min(255, round(value))))
    return bytes(result)


def decode_pcm(
    pcm: bytes,
    sample_rate: int,
    *,
    lpm: int = 120,
    ioc: int = 576,
    phasing_lines: int = 60,
    line_marker_ms: float = 25.0,
    max_lines: int = 2500,
) -> WefaxImage:
    """Decode a continuous WEFAX image after the configured phasing sequence."""
    if ioc not in SUPPORTED_IOC:
        raise ValueError(f"IOC must be one of {SUPPORTED_IOC}")
    if lpm not in SUPPORTED_LPM:
        raise ValueError(f"line rate must be one of {SUPPORTED_LPM}")
    if not math.isfinite(line_marker_ms) or not 0 <= line_marker_ms <= 100:
        raise ValueError("line_marker_ms must be between 0 and 100")
    if not 1 <= max_lines <= 10000:
        raise ValueError("max_lines must be in 1..10000")
    gray = fm_discriminator(pcm, sample_rate)
    image_start, line_period = _find_phasing_train(gray, sample_rate, lpm, phasing_lines)
    stop_boundary = find_aligned_stop_boundary(
        gray, sample_rate, image_start, line_period
    )
    marker = int(round(sample_rate * line_marker_ms / 1000.0))
    image_limit = min(len(gray), stop_boundary if stop_boundary is not None else len(gray))
    span_lines = max(0.0, (image_limit - image_start) / line_period)
    available = max(0, int(round(span_lines)) if stop_boundary is not None else int(span_lines))
    rows = min(max_lines, available)
    if rows < 1:
        raise WefaxDecodeError("phasing found but no complete image scan lines follow")
    width = int(round(ioc * math.pi))
    pixels = bytearray()
    for row in range(rows):
        line_start = int(round(image_start + row * line_period))
        data_start = line_start + marker
        line_end = int(round(image_start + (row + 1) * line_period))
        # Stop-tone acquisition is windowed; its estimated onset can land a
        # handful of samples before the mathematical scan-line boundary.
        # Permit a small timing tolerance, then clip to the observed boundary.
        boundary_tolerance = max(2, int(round(line_period * 0.02)))
        if data_start >= line_end or line_end > image_limit + boundary_tolerance:
            break
        line_end = min(line_end, image_limit)
        pixels.extend(_resample_line(gray[data_start:line_end], width))
    height = len(pixels) // width
    if height < 1:
        raise WefaxDecodeError("no complete image lines could be reconstructed")
    return WefaxImage(width, height, ioc, lpm, sample_rate, bytes(pixels[:height * width]))


def decode_wav(
    path: str | Path,
    *,
    lpm: int = 120,
    ioc: int = 576,
    phasing_lines: int = 60,
    max_lines: int = 2500,
) -> WefaxImage:
    pcm, sample_rate = read_wav(path)
    return decode_pcm(
        pcm, sample_rate, lpm=lpm, ioc=ioc,
        phasing_lines=phasing_lines, max_lines=max_lines,
    )
