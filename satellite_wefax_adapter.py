"""Receive-only satellite capture adapter for continuous WEFAX audio.

Consumes a precomputed orbital pass window and a receiver-captured WEFAX WAV.
It does not predict orbits, control SDR power, transmit RF, or treat the capture
as RP-13 traffic. Images publish only after phasing, reconstruction and stop check.
"""
from __future__ import annotations

from dataclasses import dataclass
from io import BytesIO
import math
import wave
from typing import Any

from lweb_map_runtime import LWebMapRuntime
from lweb_resource_engine import ResourceManifest
from wefax_modem import (
    SUPPORTED_IOC, SUPPORTED_LPM, WefaxDecodeError, decode_pcm,
    find_aligned_stop_boundary, fm_discriminator, find_phasing_end,
)

SPEED_OF_LIGHT_KM_S = 299_792.458


@dataclass(frozen=True)
class OrbitalPassWindow:
    """Precomputed UTC-epoch-ms window; AOS/LOS must already use the elevation mask.

    Positive range rate means receding. This record does not compute orbital geometry.
    """
    satellite_name: str
    norad_id: int
    carrier_hz: float
    aos_ms: int
    los_ms: int
    max_elevation_deg: float
    range_rate_km_s: float

    def __post_init__(self) -> None:
        if not self.satellite_name or len(self.satellite_name) > 128:
            raise ValueError("satellite_name is required and limited to 128 characters")
        if not 1 <= int(self.norad_id) <= 999_999:
            raise ValueError("NORAD ID must be a positive catalog number")
        if not math.isfinite(self.carrier_hz) or self.carrier_hz <= 0:
            raise ValueError("carrier_hz must be finite and positive")
        if (not isinstance(self.aos_ms, int) or isinstance(self.aos_ms, bool)
                or not isinstance(self.los_ms, int) or isinstance(self.los_ms, bool)
                or self.aos_ms < 0 or self.los_ms <= self.aos_ms):
            raise ValueError("pass window requires non-negative AOS and LOS after AOS")
        if (not math.isfinite(self.max_elevation_deg)
                or not -90.0 <= self.max_elevation_deg <= 90.0):
            raise ValueError("max elevation must be within -90..90 degrees")
        if (not math.isfinite(self.range_rate_km_s)
                or abs(self.range_rate_km_s) >= SPEED_OF_LIGHT_KM_S):
            raise ValueError("range rate must be finite and physically subluminal")


class SatelliteWefaxAdapter:
    """Receive-only WEFAX-to-LWeb resource adapter.

    should_wake_sdr is only a scheduling predicate. Hardware power control
    must be supplied by a separate, measured receiver controller.
    """
    def __init__(
        self, map_runtime: LWebMapRuntime, *, min_elevation_deg: float = 15.0,
        require_stop_tone: bool = True,
    ) -> None:
        if not isinstance(map_runtime, LWebMapRuntime):
            raise TypeError("map_runtime must be an LWebMapRuntime")
        if map_runtime.resource_engine is None:
            raise ValueError("LWebMapRuntime must have an attached LWebResourceEngine")
        if not math.isfinite(min_elevation_deg) or not -5 <= min_elevation_deg <= 90:
            raise ValueError("min_elevation_deg must be within -5..90")
        self.runtime = map_runtime
        self.resources = map_runtime.resource_engine
        self.min_elevation_deg = float(min_elevation_deg)
        self.require_stop_tone = bool(require_stop_tone)

    @staticmethod
    def doppler_corrected_carrier_hz(nominal_hz: float, range_rate_km_s: float) -> float:
        """First-order RF tuning target; positive range rate is receding."""
        if not math.isfinite(nominal_hz) or nominal_hz <= 0:
            raise ValueError("nominal RF frequency must be finite and positive")
        if not math.isfinite(range_rate_km_s) or abs(range_rate_km_s) >= SPEED_OF_LIGHT_KM_S:
            raise ValueError("range rate must be finite and subluminal")
        return nominal_hz * (1.0 - range_rate_km_s / SPEED_OF_LIGHT_KM_S)

    def should_wake_sdr(self, pass_win: OrbitalPassWindow, now_ms: int) -> bool:
        """Return pass eligibility only; AOS/LOS must be mask-crossing times.

        This method does not calculate instantaneous elevation or control hardware.
        """
        if not isinstance(pass_win, OrbitalPassWindow):
            raise TypeError("pass_win must be an OrbitalPassWindow")
        if not isinstance(now_ms, int) or isinstance(now_ms, bool) or now_ms < 0:
            raise ValueError("now_ms must be a non-negative integer")
        return (pass_win.max_elevation_deg >= self.min_elevation_deg
                and pass_win.aos_ms <= now_ms <= pass_win.los_ms)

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

    def ingest_satellite_wefax_pass(
        self, *, pass_win: OrbitalPassWindow, wav_bytes: bytes, now_ms: int,
        resource_name: str, lpm: int = 120, ioc: int = 576,
        phasing_lines: int = 60, max_lines: int = 2500,
    ) -> dict[str, Any]:
        """Decode received WEFAX audio and publish its PGM as a local resource.

        No RP-13 peer identity, capability, baseline or framebuffer is created
        or modified. Satellite/pass labels are caller-supplied provenance, not
        cryptographic identity or authentication.
        """
        if not self.should_wake_sdr(pass_win, now_ms):
            raise RuntimeError(f"capture outside eligible pass window for {pass_win.satellite_name}")
        if lpm not in SUPPORTED_LPM or ioc not in SUPPORTED_IOC:
            raise ValueError("unsupported WEFAX profile")
        pcm, sample_rate = self._read_wav_bytes(wav_bytes)

        # A decoder can salvage a truncated capture. A satellite resource must
        # not be marked complete unless the configured stop sequence is found.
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
        manifest: ResourceManifest = self.resources.publish_local(
            name=canonical, body=body, revision=revision,
            media_type="image/x-portable-graymap", issued_at=now_ms // 1000,
            publisher=f"satellite-rx:{pass_win.norad_id}",
        )
        return {
            "mode": "receive-only",
            "satellite": pass_win.satellite_name,
            "norad_id": pass_win.norad_id,
            "aos_ms": pass_win.aos_ms,
            "los_ms": pass_win.los_ms,
            "max_elevation_deg": pass_win.max_elevation_deg,
            "nominal_carrier_hz": pass_win.carrier_hz,
            "rf_tuning_target_hz": self.doppler_corrected_carrier_hz(
                pass_win.carrier_hz, pass_win.range_rate_km_s
            ),
            "range_rate_km_s": pass_win.range_rate_km_s,
            "image_width": image.width,
            "image_height": image.height,
            "sample_rate": image.sample_rate,
            "lpm": image.lpm,
            "ioc": image.ioc,
            "resource_rid": manifest.rid,
            "content_cid": manifest.cid,
            "revision": manifest.revision,
            "publisher": manifest.publisher,
            "received_at_ms": now_ms,
            "transmit_enabled": False,
        }
