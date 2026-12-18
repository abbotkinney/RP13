"""Switchboard: the engine that decides.

Sender side, it looks at what you want to say and who you are saying it to, then
picks the cheapest canonical RP-13 v1 frame sequence that the receiver will admit:

  position -> TABLE_PTR (13 B, needs a bound session + matching anchor table)
              or KEYFRAME (13 B, always admissible)
  image    -> SPARSE: HELLO + only changed rows, when the receiver's baseline is
              confirmed identical (by content hash, out of band)
              or SNAPSHOT: HELLO + all 60 rows against the zero baseline
  hello    -> HELLO

Receiver side, every frame still goes through the reference UnifiedRP13Engine
unchanged. The switchboard never guesses a profile from frame length and never
falls back from a protected profile.

The "delta problem" fix: FAX_DELTA is XOR, so a sparse update is only safe when
both ends hold the same baseline. Switchboard tracks, per peer, the SHA-256 of
the framebuffer the peer has *confirmed*. Sparse is chosen only when that hash
equals the sender's idea of the peer's baseline. Anything else (unknown, stale,
mismatched) falls back to a full snapshot. After a snapshot the baseline is
known exactly (zero XOR rows = the image itself) so the next update can be sparse
again once the peer confirms.
"""
from __future__ import annotations

import hashlib
from dataclasses import dataclass, field

from . import _VENDOR  # noqa: F401  (adds vendor to sys.path)
import rp13_codec as codec
from rp13_engine import UnifiedRP13Engine, PROFILE_RP13_V1

FB_BYTES, ROW_BYTES, ROWS = 600, 10, 60


def fb_hash(fb: bytes) -> str:
    return hashlib.sha256(bytes(fb)).hexdigest()


@dataclass(frozen=True)
class Plan:
    kind: str                 # what was chosen
    frames: tuple             # canonical 13-byte frames, in send order
    reason: str               # why
    alternatives: dict = field(default_factory=dict)   # option -> frame count

    @property
    def bytes_on_air(self) -> int:
        return 13 * len(self.frames)


@dataclass
class PeerView:
    """What the sender knows about one receiver."""
    node_id: int
    session_bound: bool = False         # transport binds this peer (TABLE_PTR / FAX_DELTA need it)
    table_hash: int = 0                 # anchor table the peer advertised
    confirmed_fb_hash: str | None = None  # framebuffer hash the peer confirmed


class Switchboard:
    def __init__(self, node_id: int, anchors_bin: bytes, caps_mask: int):
        if not 1 <= node_id <= 0xFFFE:
            raise ValueError("node_id must be 1..65534")
        self.node_id, self.caps = node_id, caps_mask
        self.anchors_bin = bytes(anchors_bin)
        self.anchor_hash = codec.anchors_crc32(self.anchors_bin)
        self.anchors = [(int.from_bytes(self.anchors_bin[i:i + 4], "big", signed=True),
                         int.from_bytes(self.anchors_bin[i + 4:i + 8], "big", signed=True))
                        for i in range(0, len(self.anchors_bin), 8)]
        self.peers: dict[int, PeerView] = {}
        self._sent_fb: dict[int, bytes] = {}     # what we believe each peer now holds
        self._uptime_s = 0

    # ---------------- sender ----------------
    def peer(self, node_id: int) -> PeerView:
        return self.peers.setdefault(node_id, PeerView(node_id))

    def hello(self, uptime_s: int = 0) -> bytes:
        return codec.pack_hello(self.node_id, self.caps, self.anchor_hash, int(uptime_s) & 0xFFFFFFFF)

    def _nearest_anchor(self, lat_e7: int, lon_e7: int):
        best = None
        for idx, (alat, alon) in enumerate(self.anchors):
            dy, dx = lat_e7 - alat, lon_e7 - alon
            if -0x8000 <= dx <= 0x7FFF and -0x8000 <= dy <= 0x7FFF and idx <= 0xFFFF:
                d = dx * dx + dy * dy
                if best is None or d < best[0]:
                    best = (d, idx, dx, dy)
        return best

    def plan_position(self, to: int, lat_e7: int, lon_e7: int, tick: int = 0) -> Plan:
        p = self.peer(to)
        key = codec.pack_keyframe(self.node_id, lat_e7, lon_e7, tick & 0xFFFF)
        alts = {"KEYFRAME": 1}
        near = self._nearest_anchor(lat_e7, lon_e7)
        if near is None:
            return Plan("KEYFRAME", (key,), "no anchor close enough (offset must fit ±32767e-7 deg, about 360 m)", alts)
        alts["TABLE_PTR"] = 1
        if not p.session_bound:
            return Plan("KEYFRAME", (key,), "TABLE_PTR needs a transport-bound session", alts)
        if p.table_hash != self.anchor_hash:
            return Plan("KEYFRAME", (key,), "peer anchor table differs or is unknown", alts)
        _, idx, dx, dy = near
        ptr = codec.pack_table_ptr(idx, dx, dy, tick & 0xFFFF)
        return Plan("TABLE_PTR", (ptr,), f"anchor {idx} shared; offset fits", alts)

    def plan_image(self, to: int, image: bytes) -> Plan:
        image = bytes(image)
        if len(image) != FB_BYTES:
            raise ValueError("image must be exactly 600 bytes (80x60, 1bpp)")
        if not self.caps & codec.CAP_FAX:
            raise ValueError("this node does not advertise FAX capability")
        p = self.peer(to)
        hello = self.hello()
        snapshot = (hello,) + tuple(codec.pack_fax_delta(r, image[r * ROW_BYTES:(r + 1) * ROW_BYTES])
                                    for r in range(ROWS))
        alts = {"SNAPSHOT": len(snapshot)}
        believed = self._sent_fb.get(to)
        if not p.session_bound:
            return Plan("SNAPSHOT", snapshot, "FAX_DELTA needs a transport-bound session", alts)
        if believed is None or p.confirmed_fb_hash != fb_hash(believed):
            why = "no confirmed baseline" if p.confirmed_fb_hash is None else "peer baseline not confirmed equal"
            self._sent_fb[to] = image          # after a snapshot the peer holds exactly `image`
            return Plan("SNAPSHOT", snapshot, why + "; full snapshot is self-contained", alts)
        rows = []
        for r in range(ROWS):
            old = believed[r * ROW_BYTES:(r + 1) * ROW_BYTES]
            new = image[r * ROW_BYTES:(r + 1) * ROW_BYTES]
            if old != new:
                rows.append(codec.pack_fax_delta(r, bytes(a ^ b for a, b in zip(old, new))))
        sparse = (hello,) + tuple(rows)
        alts["SPARSE"] = len(sparse)
        if len(sparse) >= len(snapshot):
            self._sent_fb[to] = image
            return Plan("SNAPSHOT", snapshot, "every row changed; sparse saves nothing", alts)
        self._sent_fb[to] = image
        p.confirmed_fb_hash = None             # must be re-confirmed before the next sparse
        return Plan("SPARSE", sparse, f"baseline confirmed; {len(rows)} of 60 rows changed", alts)

    def snapshot_frames_for_zero_baseline_peer(self, to: int, image: bytes) -> Plan:
        """Force a snapshot (e.g. when a receiver reports a hash mismatch)."""
        self.peer(to).confirmed_fb_hash = None
        self._sent_fb.pop(to, None)
        return self.plan_image(to, image)

    def confirm(self, peer_id: int, reported_fb_hash: str) -> bool:
        """Record a receiver's out-of-band report of its framebuffer hash.
        Returns True when it matches what we sent (sparse becomes allowed)."""
        p = self.peer(peer_id)
        ok = peer_id in self._sent_fb and reported_fb_hash == fb_hash(self._sent_fb[peer_id])
        p.confirmed_fb_hash = reported_fb_hash if ok else None
        if not ok:
            self._sent_fb.pop(peer_id, None)
        return ok


class Receiver:
    """Reference engine plus burst staging, so snapshots and sparse updates can't be confused.

    FAX rows from a peer are held until the burst ends (the peer's next HELLO, a
    non-FAX frame from that peer, or end_burst()). Then:
      * exactly rows 0..59, each once  -> SNAPSHOT: framebuffer reset to zero, rows applied
      * anything fewer, no duplicates  -> SPARSE: rows XORed onto the current framebuffer
      * duplicates                     -> whole burst dropped (fail closed)
    Every frame is still admitted by the unmodified UnifiedRP13Engine.
    """

    def __init__(self, anchors_bin: bytes, **kw):
        self.engine = UnifiedRP13Engine(anchors_bin, **kw)
        self._burst: dict[int, list] = {}
        self.log: list = []

    def _ctx(self, peer_id):
        return {"node_id": peer_id} if peer_id is not None else None

    def ingest(self, frame: bytes, *, now_ms: int, peer_id: int | None):
        frame = bytes(frame)
        is_fax = len(frame) == codec.FRAME_SIZE and (frame[0] & 0x3F) == codec.OP_FAX_DELTA
        if peer_id is not None and not is_fax and peer_id in self._burst:
            self.end_burst(peer_id, now_ms=now_ms)
        if is_fax and peer_id is not None:
            self._burst.setdefault(peer_id, []).append(frame)
            return "staged"
        return self.engine.process_frame(frame, now_ms=now_ms, peer_context=self._ctx(peer_id),
                                         profile=PROFILE_RP13_V1)

    def end_burst(self, peer_id: int, *, now_ms: int) -> str:
        rows = self._burst.pop(peer_id, [])
        if not rows:
            return "empty"
        idx = [int.from_bytes(f[1:3], "big") for f in rows]
        if len(set(idx)) != len(idx):
            self.log.append(("dropped_duplicate_rows", peer_id)); return "dropped"
        st = self.engine.state
        saved = bytes(st.fax[peer_id]) if peer_id in st.fax else None
        kind = "snapshot" if sorted(idx) == list(range(ROWS)) else "sparse"
        if kind == "snapshot" and saved is not None:
            st.fax[peer_id] = bytearray(FB_BYTES)
        results = [self.engine.process_frame(f, now_ms=now_ms, peer_context=self._ctx(peer_id),
                                             profile=PROFILE_RP13_V1) for f in rows]
        if not all(r.accepted for r in results):
            if saved is not None and peer_id in st.fax:
                st.fax[peer_id] = bytearray(saved)        # roll back: no partial images
            self.log.append(("rejected_burst", peer_id, [r.reason for r in results if not r.accepted][:1]))
            return "rejected"
        self.log.append((kind, peer_id, len(rows)))
        return kind

    def ingest_plan(self, plan: Plan, *, now_ms: int, peer_id: int):
        out = [self.ingest(f, now_ms=now_ms, peer_id=peer_id) for f in plan.frames]
        out.append(self.end_burst(peer_id, now_ms=now_ms))
        return out

    def fb_hash(self, node_id: int) -> str | None:
        fb = self.engine.state.fax.get(node_id)
        return fb_hash(fb) if fb is not None else None
