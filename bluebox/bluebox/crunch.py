"""Crunch: the 2600 Hz glitch turned into a feature, and its reverse.

The original glitch (1971, the Cap'n Crunch whistle): long-distance trunks carried
their control signal, a 2600 Hz tone, in the same audio band as the call. Anyone who
could whistle 2600 Hz into the mouthpiece could talk to the switch. Data and control
shared one channel, so data could pretend to be control.

The feature: BlueBox uses 2600 Hz as a *local wake/attention* tone ("seize") in front
of an audio-FSK burst. A receiver that hears it starts listening. That's all it does.
It never admits a peer, never proves identity, never grants anything (same boundary
as LoraBell's 2600+1850 knock).

The reverse (what the phone network eventually did, SS7 / common-channel signalling):
control never travels in the payload band.
  * talk-off guard: a payload burst that carries 2600 Hz energy is refused, so data
    can't masquerade as signalling and signalling can't corrupt data
  * out-of-band channel: supervisory events go on a separate SignalChannel object
    (in a real deployment, a different transport or time slot), never mixed into the
    payload stream; the payload decoder never interprets tones as commands.

Pure Python, no numpy. Audio is mono signed 16-bit little-endian at 48 kHz, matching
the vendored audio_fsk_transport (1200/2200 Hz BFSK, CRC-16).
"""
from __future__ import annotations

import math
import struct
from dataclasses import dataclass, field

from . import _VENDOR  # noqa: F401
import audio_fsk_transport as fsk

RATE = fsk.SAMPLE_RATE
SEIZE_HZ = 2600
SEIZE_MS = 120
GAP_MS = 40
GUARD_RATIO = 0.05      # 2600 Hz energy above 5% of total in-burst energy = talk-off


def tone(freq: float, ms: int, amplitude: int = 9000) -> bytes:
    n = int(RATE * ms / 1000)
    return struct.pack("<%dh" % n, *(int(amplitude * math.sin(2 * math.pi * freq * i / RATE)) for i in range(n)))


def silence(ms: int) -> bytes:
    return b"\x00\x00" * int(RATE * ms / 1000)


def _samples(pcm: bytes):
    return struct.unpack("<%dh" % (len(pcm) // 2), pcm[: len(pcm) // 2 * 2])


def goertzel_power(samples, freq: float) -> float:
    n = len(samples)
    if not n:
        return 0.0
    k = round(n * freq / RATE)
    w = 2 * math.pi * k / n
    c = 2 * math.cos(w)
    s1 = s2 = 0.0
    for x in samples:
        s0 = x + c * s1 - s2
        s2, s1 = s1, s0
    return (s1 * s1 + s2 * s2 - c * s1 * s2) / n


def band_share(samples, freq: float) -> float:
    total = sum(x * x for x in samples) or 1
    return goertzel_power(samples, freq) * 2 / total


def has_seize(pcm: bytes, ms: int = SEIZE_MS) -> bool:
    s = _samples(pcm[: 2 * int(RATE * ms / 1000)])
    return len(s) > 0 and band_share(s, SEIZE_HZ) > 0.5


def talk_off(pcm: bytes, window_ms: int = 20) -> bool:
    """True when any window of a payload burst carries in-band 2600 Hz signalling energy."""
    s = _samples(pcm)
    w = int(RATE * window_ms / 1000)
    for i in range(0, max(1, len(s) - w + 1), w):
        win = s[i:i + w]
        if sum(x * x for x in win) > 1e3 * len(win) and band_share(win, SEIZE_HZ) > GUARD_RATIO:
            return True
    return False


@dataclass
class SignalChannel:
    """Out-of-band supervision. Events here never touch payload decoding."""
    events: list = field(default_factory=list)

    def post(self, kind: str, **detail):
        if kind not in ("seize", "release", "busy"):
            raise ValueError("unknown supervisory event")
        self.events.append({"kind": kind, **detail})


def transmit(frame: bytes, *, seize: bool = True) -> bytes:
    """[2600 Hz seize] [gap] [FSK burst]. The seize tone is attention only."""
    burst = fsk.modulate_pcm(frame)
    return (tone(SEIZE_HZ, SEIZE_MS) + silence(GAP_MS) if seize else b"") + burst


def receive(pcm: bytes, signals: SignalChannel | None = None) -> bytes:
    """Split seize from payload, guard the payload band, then decode one RP-13 frame.

    Raises ValueError on talk-off or a bad burst. The seize tone, if present, is
    reported on the SignalChannel and then discarded; it has no other effect.
    """
    head = 2 * int(RATE * (SEIZE_MS + GAP_MS) / 1000)
    if has_seize(pcm):
        if signals is not None:
            signals.post("seize")
        payload = pcm[head:]
    else:
        payload = pcm
    if talk_off(payload):
        raise ValueError("talk-off: in-band 2600 Hz energy inside a payload burst; refused")
    return fsk.demodulate_pcm(payload)
