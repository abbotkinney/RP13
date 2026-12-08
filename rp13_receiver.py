"""Receiver-side RP-13 state resolver.

The wire stays fixed at 13 bytes. This module owns the local context required
to resolve pointers: peer table hashes, anchor bytes, cached page templates,
leased (node_id, page_id) directory entries, and per-peer FAX baselines.
"""
from __future__ import annotations

from dataclasses import dataclass, field
import struct
import time
from typing import Callable

import rp13_codec as codec


@dataclass
class PageTemplate:
    template_id: int
    slots: set[int]
    actions: set[int] = field(default_factory=set)


@dataclass
class DirectoryEntry:
    node_id: int
    page_id: int
    template_id: int
    theme: int
    flags: int
    slug: str
    last_seen: float
    slots: dict[int, str] = field(default_factory=dict)


@dataclass
class PeerState:
    node_id: int
    table_hash: int
    uptime_s: int
    last_seen: float


class ReceiverState:
    """Deterministic local resolver; transport supplies peer_id for context-only opcodes."""

    def __init__(self, anchors_bin: bytes, lease_seconds: float = 60.0,
                 clock: Callable[[], float] = time.monotonic):
        if len(anchors_bin) == 0 or len(anchors_bin) % 8:
            raise ValueError("anchors.bin must contain whole 8-byte anchor records")
        self.anchors_bin = bytes(anchors_bin)
        self.anchor_hash = codec.anchors_crc32(self.anchors_bin)
        self.anchors = [
            struct.unpack_from(">ii", self.anchors_bin, offset)
            for offset in range(0, len(self.anchors_bin), 8)
        ]
        self.lease_seconds = float(lease_seconds)
        if self.lease_seconds <= 0:
            raise ValueError("lease_seconds must be positive")
        self.clock = clock
        self.templates: dict[int, PageTemplate] = {}
        self.peers: dict[int, PeerState] = {}
        self.directory: dict[tuple[int, int], DirectoryEntry] = {}
        self.fax: dict[int, bytearray] = {}
        self.counters = {"accepted": 0, "dropped": 0, "unknown_template": 0,
                         "unknown_slot": 0, "table_mismatch": 0,
                         "missing_fax_baseline": 0, "ambiguous_legacy_patch": 0}

    def register_template(self, template_id: int, slots, actions=()):
        if not 0 <= int(template_id) <= 255:
            raise ValueError("template_id must fit u8")
        slot_set, action_set = set(map(int, slots)), set(map(int, actions))
        if any(not 1 <= x <= 255 for x in slot_set | action_set):
            raise ValueError("slot/action IDs must be in 1..255")
        self.templates[int(template_id)] = PageTemplate(int(template_id), slot_set, action_set)

    def install_fax_baseline(self, peer_id: int, baseline: bytes):
        if len(baseline) != 80 * 60 // 8:
            raise ValueError("FAX baseline must be exactly 600 bytes (80x60, 1bpp)")
        self.fax[int(peer_id)] = bytearray(baseline)

    def expire(self, now=None):
        now = self.clock() if now is None else now
        stale = [key for key, entry in self.directory.items()
                 if now - entry.last_seen > self.lease_seconds]
        for key in stale:
            del self.directory[key]
        stale_peers = [node for node, peer in self.peers.items()
                       if now - peer.last_seen > self.lease_seconds]
        for node in stale_peers:
            del self.peers[node]
        return stale

    def _drop(self, reason):
        self.counters["dropped"] += 1
        return {"status": "drop", "reason": reason}

    def process(self, frame: bytes, peer_id: int | None = None, now=None):
        now = self.clock() if now is None else now
        decoded = codec.decode(frame, strict=False)
        if decoded is None:
            return self._drop("invalid_frame")
        op = decoded["opcode"]

        if op == codec.OP_HELLO:
            node = decoded["node_id"]
            if node in (0, 0xFFFF):
                return self._drop("reserved_node_id")
            self.peers[node] = PeerState(node, decoded["table_hash"],
                                         decoded["uptime_s"], now)
            self.counters["accepted"] += 1
            return {"status": "accepted", "kind": "hello", "node_id": node,
                    "table_match": decoded["table_hash"] == self.anchor_hash}

        if op == codec.OP_TABLE_PTR:
            if peer_id is None or peer_id not in self.peers:
                return self._drop("unknown_peer_context")
            peer = self.peers[peer_id]
            peer.last_seen = now
            if peer.table_hash != self.anchor_hash:
                self.counters["table_mismatch"] += 1
                return self._drop("anchor_table_hash_mismatch")
            idx = decoded["anchor_idx"]
            if idx >= len(self.anchors):
                return self._drop("anchor_index_out_of_range")
            lat, lon = self.anchors[idx]
            lat += decoded["dy_i16"]
            lon += decoded["dx_i16"]
            if not -900000000 <= lat <= 900000000 or not -1800000000 <= lon <= 1800000000:
                return self._drop("coordinate_out_of_range")
            self.counters["accepted"] += 1
            return {"status": "accepted", "kind": "table_ptr", "node_id": peer_id,
                    "lat_e7": lat, "lon_e7": lon, "state_id": decoded["state_id"],
                    "aux": decoded["aux"]}

        if op == codec.OP_FAX_DELTA:
            if peer_id is None or peer_id not in self.fax:
                self.counters["missing_fax_baseline"] += 1
                return self._drop("missing_fax_baseline")
            row = decoded["row_y"]
            if row >= 60:
                return self._drop("fax_row_out_of_range")
            base = self.fax[peer_id]
            offset = row * 10
            mask = decoded["xor_mask"]
            for i in range(10):
                base[offset + i] ^= mask[i]
            self.counters["accepted"] += 1
            return {"status": "accepted", "kind": "fax_delta", "peer_id": peer_id,
                    "row_y": row, "framebuffer": bytes(base)}

        if op == codec.OP_WEB_OPEN:
            node, page, template_id = decoded["node_id"], decoded["page_id"], decoded["tpl_id"]
            if node in (0, 0xFFFF) or page == 0:
                return self._drop("invalid_page_identity")
            template = self.templates.get(template_id)
            if template is None:
                self.counters["unknown_template"] += 1
                return self._drop("template_not_installed")
            key = (node, page)
            entry = DirectoryEntry(node, page, template_id, decoded["theme"],
                                   decoded["flags"], decoded["slug_short"], now)
            self.directory[key] = entry
            self.counters["accepted"] += 1
            return {"status": "accepted", "kind": "web_open", "key": key,
                    "template_id": template_id, "slug": entry.slug}

        if op in (codec.OP_WEB_PATCH_EX, codec.OP_WEB_PATCH):
            if op == codec.OP_WEB_PATCH_EX:
                key = (decoded["node_id"], decoded["page_id"])
                entry = self.directory.get(key)
                value_bytes = decoded["utf8_bytes"]
                slot = decoded["slot_id"]
            else:
                page = decoded["page_id"]
                matches = [entry for entry in self.directory.values() if entry.page_id == page]
                if len(matches) != 1:
                    self.counters["ambiguous_legacy_patch"] += 1
                    return self._drop("legacy_patch_unassociated_or_ambiguous")
                entry = matches[0]
                key = (entry.node_id, entry.page_id)
                slot = decoded["slot_id"]
                value_bytes = decoded["utf8_bytes"]
            if entry is None:
                return self._drop("directory_entry_missing")
            template = self.templates.get(entry.template_id)
            if template is None or slot not in template.slots:
                self.counters["unknown_slot"] += 1
                return self._drop("slot_not_in_cached_template")
            raw = value_bytes.split(b"\x00", 1)[0]
            try:
                value = raw.decode("utf-8", errors="strict")
            except UnicodeDecodeError:
                return self._drop("invalid_utf8_fragment")
            entry.slots[slot] = value
            entry.last_seen = now
            self.counters["accepted"] += 1
            return {"status": "accepted", "kind": "web_patch", "key": key,
                    "slot_id": slot, "value": value}

        if op == codec.OP_WEB_ACTION:
            page, action = decoded["page_id"], decoded["btn_id"]
            candidates = [e for e in self.directory.values() if e.page_id == page]
            if len(candidates) != 1:
                return self._drop("action_page_unassociated_or_ambiguous")
            entry = candidates[0]
            template = self.templates.get(entry.template_id)
            if template is None or action not in template.actions:
                return self._drop("action_not_in_cached_template")
            self.counters["accepted"] += 1
            return {"status": "accepted", "kind": "web_action",
                    "key": (entry.node_id, entry.page_id), "action_id": action,
                    "sender_id": decoded["sender_id"], "args": decoded["arg_bytes"]}

        return self._drop("unsupported_opcode")
