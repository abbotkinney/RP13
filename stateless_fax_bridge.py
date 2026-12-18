"""Transactional raster-image to RP13 FAX_DELTA and LWeb resource bridge.

The RP13 wire format remains unchanged. Each transfer carries one HELLO and
exactly 60 row deltas, including unchanged rows, so the receiver can detect
missing and duplicate rows without inventing a packet codec. Reconstruction
happens in an isolated engine; live peer state is never partially mutated.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Callable

import rp13_codec as codec
from lweb_map_runtime import LWebMapRuntime
from lweb_resource_engine import ResourceError, ResourceManifest
from rp13_engine import UnifiedRP13Engine
from wefax_modem import WefaxImage, decode_pcm


FRAMEBUFFER_BYTES = 600
FRAMEBUFFER_WIDTH = 80
FRAMEBUFFER_HEIGHT = 60
ROWS_PER_TRANSFER = FRAMEBUFFER_HEIGHT
FRAMES_PER_TRANSFER = 1 + ROWS_PER_TRANSFER


def image_rows_to_600b(rows: list[list[int]] | bytes | bytearray) -> bytes:
    """Pack an 80x60 binary grid; bit 1 means white/on, MSB is leftmost."""
    if isinstance(rows, (bytes, bytearray)):
        if len(rows) != FRAMEBUFFER_BYTES:
            raise ValueError("raw framebuffer must be exactly 600 bytes")
        return bytes(rows)
    if len(rows) != FRAMEBUFFER_HEIGHT or any(len(row) != FRAMEBUFFER_WIDTH for row in rows):
        raise ValueError("pixel grid must be exactly 80 columns x 60 rows")
    out = bytearray(FRAMEBUFFER_BYTES)
    for y, row in enumerate(rows):
        for x, pixel in enumerate(row):
            if pixel not in (0, 1, False, True):
                raise ValueError("binary pixel values must be 0 or 1")
            if pixel:
                out[y * 10 + (x >> 3)] |= 1 << (7 - (x & 7))
    return bytes(out)


def grayscale_image_to_600b(image: WefaxImage, *, threshold: int = 128) -> bytes:
    """Center-crop a grayscale raster to 4:3, nearest-neighbor scale to 80x60.

    Pixels >= threshold become 1 (white/on); lower values become 0.
    """
    if not isinstance(image, WefaxImage):
        raise TypeError("image must be a WefaxImage from wefax_modem")
    if image.width < 1 or image.height < 1 or len(image.pixels) != image.width * image.height:
        raise ValueError("image dimensions do not match its grayscale pixel buffer")
    if not isinstance(threshold, int) or isinstance(threshold, bool) or not 1 <= threshold <= 254:
        raise ValueError("threshold must be an integer in 1..254")

    # Center crop to the framebuffer's 4:3 aspect ratio, avoiding distortion.
    target_ratio = FRAMEBUFFER_WIDTH / FRAMEBUFFER_HEIGHT
    source_ratio = image.width / image.height
    if source_ratio > target_ratio:
        crop_width = max(1, int(image.height * target_ratio))
        left = (image.width - crop_width) // 2
        top, crop_height = 0, image.height
    else:
        crop_height = max(1, int(image.width / target_ratio))
        top = (image.height - crop_height) // 2
        left, crop_width = 0, image.width

    rows = []
    for y in range(FRAMEBUFFER_HEIGHT):
        sy = top + min(crop_height - 1, int((y + 0.5) * crop_height / FRAMEBUFFER_HEIGHT))
        row = []
        for x in range(FRAMEBUFFER_WIDTH):
            sx = left + min(crop_width - 1, int((x + 0.5) * crop_width / FRAMEBUFFER_WIDTH))
            row.append(1 if image.pixels[sy * image.width + sx] >= threshold else 0)
        rows.append(row)
    return image_rows_to_600b(rows)


def wefax_pcm_to_600b(
    pcm: bytes,
    sample_rate: int,
    *,
    lpm: int = 120,
    ioc: int = 576,
    phasing_lines: int = 60,
    threshold: int = 128,
) -> bytes:
    """Decode continuous WEFAX PCM to the canonical 600-byte RP13 framebuffer."""
    image = decode_pcm(pcm, sample_rate, lpm=lpm, ioc=ioc, phasing_lines=phasing_lines)
    return grayscale_image_to_600b(image, threshold=threshold)


def diff_600b_to_rp13_deltas(baseline: bytes, target: bytes) -> list[bytes]:
    """Return all 60 canonical row deltas, including all-zero rows.

    Sending all rows is deliberate: the receiver can prove transfer completeness
    and detect duplicate rows without changing RP13's 13-byte packet contract.
    """
    if len(baseline) != FRAMEBUFFER_BYTES or len(target) != FRAMEBUFFER_BYTES:
        raise ValueError("baseline and target must each be exactly 600 bytes")
    frames = []
    for row_y in range(FRAMEBUFFER_HEIGHT):
        start = row_y * 10
        mask = bytes(a ^ b for a, b in zip(baseline[start:start + 10], target[start:start + 10]))
        frames.append(codec.pack_fax_delta(row_y=row_y, xor_mask=mask))
    return frames


@dataclass(frozen=True)
class FaxTransfer:
    """One self-contained image snapshot; grouping metadata is outside RP13."""
    sender_node_id: int
    frames: tuple[bytes, ...]

    @property
    def complete_frame_count(self) -> int:
        return len(self.frames)


class FaxTransferError(ValueError):
    """A fax transfer failed validation or complete-image reconstruction."""


class StatelessFaxResourceBridge:
    """Stateless transfer adapter; RP13's per-peer live framebuffer is not mutated."""

    def __init__(
        self,
        map_runtime: LWebMapRuntime,
        *,
        namespace_authority: str,
        publisher_id: str,
    ) -> None:
        if not isinstance(map_runtime, LWebMapRuntime) or map_runtime.resource_engine is None:
            raise ValueError("map_runtime must have an attached LWebResourceEngine")
        if not isinstance(publisher_id, str) or not publisher_id:
            raise ValueError("publisher_id is required")
        authority = namespace_authority.lower() if isinstance(namespace_authority, str) else ""
        # Validate authority using the resource engine's canonical-name rules.
        self.resources = map_runtime.resource_engine
        self.authority = self.resources.canonicalize(f"lweb://{authority}/probe").split("/")[2]
        if self.authority not in self.resources.namespaces:
            raise ResourceError("namespace must be installed by the caller before bridge creation")
        self.runtime = map_runtime
        self.rp13 = map_runtime.rp13_engine
        self.publisher_id = publisher_id

    def next_revision(self, canonical_name: str) -> int:
        rid = self.resources.rid_for(canonical_name)
        existing = self.resources.manifests.get(rid, [])
        return max((manifest.revision for manifest in existing), default=0) + 1

    def build_transfer(
        self,
        *,
        sender_node_id: int,
        uptime_s: int,
        image_600b: bytes,
        transport_send_fn: Callable[[bytes], object] | None = None,
    ) -> FaxTransfer:
        """Build a complete 61-frame snapshot against a deterministic zero baseline."""
        if len(image_600b) != FRAMEBUFFER_BYTES:
            raise ValueError("image must be exactly 600 bytes")
        if not 1 <= sender_node_id <= 0xFFFE:
            raise ValueError("sender_node_id must be in 1..65534")
        hello = codec.pack_hello(
            node_id=sender_node_id,
            caps_mask=codec.CAP_FAX,
            table_hash=self.rp13.anchor_hash,
            uptime_s=uptime_s,
        )
        # Every snapshot starts from zero, so previous peer state is neither
        # required nor trusted. All 60 rows are sent for completeness checking.
        frames = (hello, *diff_600b_to_rp13_deltas(bytes(FRAMEBUFFER_BYTES), image_600b))
        if len(frames) != FRAMES_PER_TRANSFER or any(len(frame) != codec.FRAME_SIZE for frame in frames):
            raise AssertionError("internal transfer framing invariant failed")
        if transport_send_fn is not None:
            for frame in frames:
                transport_send_fn(frame)
        return FaxTransfer(sender_node_id=sender_node_id, frames=tuple(frames))

    def receive_and_publish(
        self,
        *,
        transfer: FaxTransfer,
        resource_path: str,
        now_ms: int,
    ) -> ResourceManifest:
        """Validate and reconstruct in isolation, then publish one complete snapshot."""
        if not isinstance(transfer, FaxTransfer):
            raise TypeError("transfer must be a FaxTransfer")
        if len(transfer.frames) != FRAMES_PER_TRANSFER:
            raise FaxTransferError("transfer must contain HELLO plus exactly 60 row frames")
        if not isinstance(now_ms, int) or isinstance(now_ms, bool) or now_ms < 0:
            raise ValueError("now_ms must be a non-negative integer")

        hello = codec.decode(transfer.frames[0], strict=False)
        if (hello is None or hello["opcode"] != codec.OP_HELLO
                or hello["node_id"] != transfer.sender_node_id
                or not (hello["caps_mask"] & codec.CAP_FAX)
                or hello["table_hash"] != self.rp13.anchor_hash):
            raise FaxTransferError("HELLO identity, FAX capability, or anchor hash mismatch")

        # Build an isolated engine with the exact installed anchor table. A failed
        # transfer cannot alter the live RP13 peer lease or framebuffer.
        anchors_bin = b"".join(codec.pack_anchor(lat, lon) for lat, lon in self.rp13.state.anchors)
        staging = UnifiedRP13Engine(anchors_bin)
        staging.install_fax_baseline(transfer.sender_node_id, bytes(FRAMEBUFFER_BYTES))
        stage_runtime = LWebMapRuntime(staging)
        hello_result = stage_runtime.process_frame(
            transfer.frames[0], now_ms=now_ms,
            peer_context={"node_id": transfer.sender_node_id},
        ).engine_result
        if not hello_result.accepted:
            raise FaxTransferError(f"HELLO rejected: {hello_result.reason}")

        seen_rows: set[int] = set()
        for frame in transfer.frames[1:]:
            decoded = codec.decode(frame, strict=False)
            if decoded is None or decoded["opcode"] != codec.OP_FAX_DELTA:
                raise FaxTransferError("transfer contains a malformed or non-FAX row frame")
            row = decoded["row_y"]
            if not 0 <= row < FRAMEBUFFER_HEIGHT or row in seen_rows:
                raise FaxTransferError("row index is out of range or duplicated")
            result = stage_runtime.process_frame(
                frame, now_ms=now_ms,
                peer_context={"node_id": transfer.sender_node_id},
            ).engine_result
            if not result.accepted or result.outcome is None or not result.outcome.applied:
                raise FaxTransferError(f"FAX row {row} rejected: {result.reason}")
            seen_rows.add(row)

        if seen_rows != set(range(FRAMEBUFFER_HEIGHT)):
            raise FaxTransferError("fax transfer is incomplete: not all 60 rows arrived")
        reconstructed = bytes(staging.state.fax[transfer.sender_node_id])
        path = resource_path.strip("/")
        if not path or any(part in ("", ".", "..") for part in path.split("/")):
            raise ValueError("resource_path must contain non-empty canonical path segments")
        canonical_name = f"lweb://{self.authority}/{path}"
        revision = self.next_revision(canonical_name)
        return self.resources.publish_local(
            name=canonical_name,
            body=reconstructed,
            revision=revision,
            media_type="application/octet-stream",
            issued_at=now_ms // 1000,
            publisher=self.publisher_id,
        )


@dataclass
class _FaxAssembly:
    hello: bytes
    rows: dict[int, bytes]
    started_at_ms: int


class FaxTransferCollector:
    """Collect one source-attributed HELLO + 60-row fax snapshot.

    RP13 FAX_DELTA rows do not carry a sender ID. The caller must therefore
    supply the admitted link/peer source ID for row frames. A transfer is
    returned only after every unique row is present; incomplete transfers
    expire and never become LWeb resources.
    """

    def __init__(
        self,
        *,
        max_inflight: int = 8,
        ttl_ms: int = 120_000,
    ) -> None:
        if max_inflight < 1 or ttl_ms < 1:
            raise ValueError("fax collector limits must be positive")
        self.max_inflight = max_inflight
        self.ttl_ms = ttl_ms
        self._pending: dict[int, _FaxAssembly] = {}

    def expire(self, now_ms: int) -> int:
        expired = [
            node_id for node_id, item in self._pending.items()
            if now_ms - item.started_at_ms >= self.ttl_ms
        ]
        for node_id in expired:
            del self._pending[node_id]
        return len(expired)

    @property
    def inflight_count(self) -> int:
        return len(self._pending)

    def ingest_frame(
        self,
        frame: bytes,
        *,
        source_node_id: int | None,
        now_ms: int,
    ) -> FaxTransfer | None:
        if not isinstance(now_ms, int) or isinstance(now_ms, bool) or now_ms < 0:
            raise ValueError("now_ms must be a non-negative integer")
        decoded = codec.decode(frame, strict=False)
        if decoded is None:
            raise FaxTransferError("invalid RP13 frame in fax stream")
        self.expire(now_ms)

        if decoded["opcode"] == codec.OP_HELLO:
            node_id = decoded["node_id"]
            if not (decoded["caps_mask"] & codec.CAP_FAX):
                return None
            if source_node_id is not None and source_node_id != node_id:
                raise FaxTransferError("link source does not match fax HELLO node ID")
            if node_id in self._pending:
                raise FaxTransferError("a fax transfer from this node is already in progress")
            if len(self._pending) >= self.max_inflight:
                raise FaxTransferError("too many concurrent fax transfers")
            self._pending[node_id] = _FaxAssembly(bytes(frame), {}, now_ms)
            return None

        if decoded["opcode"] != codec.OP_FAX_DELTA:
            return None
        if source_node_id is None or not 1 <= source_node_id <= 0xFFFE:
            raise FaxTransferError("FAX_DELTA requires an admitted source node ID")
        assembly = self._pending.get(source_node_id)
        if assembly is None:
            return None
        row = decoded["row_y"]
        if not 0 <= row < FRAMEBUFFER_HEIGHT or row in assembly.rows:
            del self._pending[source_node_id]
            raise FaxTransferError("fax row index is out of range or duplicated")
        assembly.rows[row] = bytes(frame)
        if len(assembly.rows) != FRAMEBUFFER_HEIGHT:
            return None

        del self._pending[source_node_id]
        frames = (assembly.hello,) + tuple(
            assembly.rows[index] for index in range(FRAMEBUFFER_HEIGHT)
        )
        return FaxTransfer(source_node_id, frames)
