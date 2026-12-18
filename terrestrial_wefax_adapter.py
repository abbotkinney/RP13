"""Receive-only terrestrial HF WEFAX-to-LWeb resource adapter.

Consumes a receiver-captured continuous WEFAX WAV. It has no satellite-pass
assumptions, SDR control, network capture, or RF transmit capability.
"""
from __future__ import annotations

from io import BytesIO
import math
import re
import wave
from typing import Any, Callable

from lweb_resource_engine import LWebResourceEngine, ResourceManifest
from wefax_modem import (
    SUPPORTED_IOC, SUPPORTED_LPM, WefaxDecodeError, decode_pcm,
    find_aligned_stop_boundary, find_phasing_end, fm_discriminator,
)


_SOURCE_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,63}\Z")


class TerrestrialWefaxAdapter:
    """Decode a terrestrial radiofax capture and publish its PGM as a resource.

    source_id is an operator-supplied provenance label, not authenticated
    receiver identity. The adapter deliberately does not fetch URLs or control
    SDRs; capture acquisition remains the receiver's responsibility.
    """

    def __init__(
        self, resources: LWebResourceEngine, *,
        require_stop_tone: bool = True,
        signer: Callable[[ResourceManifest], bytes] | None = None,
    ) -> None:
        if not isinstance(resources, LWebResourceEngine):
            raise TypeError("resources must be an LWebResourceEngine")
        if signer is not None and not callable(signer):
            raise TypeError("signer must be callable")
        self.resources = resources
        self.require_stop_tone = bool(require_stop_tone)
        self.signer = signer

    @staticmethod
    def _read_wav_bytes(wav_bytes: bytes) -> tuple[bytes, int]:
        if not isinstance(wav_bytes, bytes) or not wav_bytes:
            raise ValueError("wav_bytes must be non-empty bytes")
        try:
            with wave.open(BytesIO(wav_bytes), "rb") as src:
                rate = src.getframerate()
                if (src.getnchannels() != 1 or src.getsampwidth() != 2
                        or src.getcomptype() != "NONE" or rate not in (8000, 48000)):
                    raise ValueError("expected mono S16LE PCM WAV at 8000 or 48000 Hz")
                count = src.getnframes()
                pcm = src.readframes(count)
                if count < 2 or len(pcm) != count * 2:
                    raise ValueError("WAV is empty or truncated")
                return pcm, rate
        except (wave.Error, EOFError) as exc:
            raise ValueError(f"invalid WEFAX WAV: {exc}") from exc

    def ingest(
        self, *, wav_bytes: bytes, received_at_ms: int, resource_name: str,
        source_id: str, station: str, assigned_frequency_hz: float | None = None,
        carrier_frequency_hz: float | None = None, lpm: int = 120,
        ioc: int = 576, phasing_lines: int = 60, max_lines: int = 2500,
    ) -> dict[str, Any]:
        """Decode and publish only after the configured completeness checks pass."""
        if not isinstance(received_at_ms, int) or isinstance(received_at_ms, bool) or received_at_ms < 0:
            raise ValueError("received_at_ms must be a non-negative UTC epoch millisecond value")
        if not isinstance(source_id, str) or not _SOURCE_ID.fullmatch(source_id):
            raise ValueError("source_id must be 1..64 ASCII letters, digits, dots, underscores or hyphens")
        if not isinstance(station, str) or not station.strip() or len(station) > 128:
            raise ValueError("station is required and limited to 128 characters")
        for label, frequency in (
            ("assigned_frequency_hz", assigned_frequency_hz),
            ("carrier_frequency_hz", carrier_frequency_hz),
        ):
            if frequency is not None and (
                isinstance(frequency, bool) or not isinstance(frequency, (int, float))
                or not math.isfinite(frequency) or frequency <= 0
            ):
                raise ValueError(f"{label} must be finite and positive when supplied")
        if lpm not in SUPPORTED_LPM or ioc not in SUPPORTED_IOC:
            raise ValueError("unsupported WEFAX profile")
        if not isinstance(max_lines, int) or isinstance(max_lines, bool) or max_lines < 1:
            raise ValueError("max_lines must be a positive integer")

        pcm, sample_rate = self._read_wav_bytes(wav_bytes)
        if self.require_stop_tone:
            gray = fm_discriminator(pcm, sample_rate)
            image_start = find_phasing_end(
                gray, sample_rate, lpm=lpm, phasing_lines=phasing_lines
            )
            line_period = sample_rate * 60.0 / lpm
            if find_aligned_stop_boundary(gray, sample_rate, image_start, line_period) is None:
                raise WefaxDecodeError("capture has no verified WEFAX stop-tone sequence")

        image = decode_pcm(
            pcm, sample_rate, lpm=lpm, ioc=ioc,
            phasing_lines=phasing_lines, max_lines=max_lines,
        )
        body = image.to_pgm()
        canonical = self.resources.canonicalize(resource_name)
        rid = self.resources.rid_for(canonical)
        previous = self.resources.manifests.get(rid, [])
        revision = max((item.revision for item in previous), default=0) + 1
        issued_at = received_at_ms // 1000
        publisher = f"terrestrial-rx:{source_id}"
        signature = None
        if self.signer is not None:
            unsigned_manifest = ResourceManifest(
                canonical_name=canonical,
                rid=rid,
                revision=revision,
                cid=self.resources.cid_for(body),
                size=len(body),
                media_type="image/x-portable-graymap",
                schema_id=None,
                schema_version=None,
                issued_at=issued_at,
                expires_at=None,
                publisher=publisher,
                dependencies=(),
                signature=None,
            )
            signature = self.signer(unsigned_manifest)
            if not isinstance(signature, bytes) or not signature:
                raise ValueError("signer must return non-empty signature bytes")
        manifest: ResourceManifest = self.resources.publish_local(
            name=canonical, body=body, revision=revision,
            media_type="image/x-portable-graymap",
            issued_at=issued_at, publisher=publisher,
            signature=signature,
        )
        return {
            "mode": "receive-only",
            "source_id": source_id,
            "station": station.strip(),
            "assigned_frequency_hz": assigned_frequency_hz,
            "carrier_frequency_hz": carrier_frequency_hz,
            "received_at_ms": received_at_ms,
            "image_width": image.width,
            "image_height": image.height,
            "sample_rate": image.sample_rate,
            "lpm": image.lpm,
            "ioc": image.ioc,
            "resource_rid": manifest.rid,
            "content_cid": manifest.cid,
            "revision": manifest.revision,
            "publisher": manifest.publisher,
            "transmit_enabled": False,
        }
