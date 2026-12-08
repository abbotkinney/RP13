"""RP-13 receiver admission engine.

The wire remains a fixed 13-byte frame. This module applies identity,
prerequisite, and lease gates before mutating receiver-local state.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Any

import rp13_codec as codec


class ApplyReason(str, Enum):
    APPLIED = "APPLIED"
    DROP_BAD_ID = "DROP_BAD_ID"
    DROP_HASH_MISMATCH = "DROP_HASH_MISMATCH"
    DROP_AMBIGUOUS_HOST = "DROP_AMBIGUOUS_HOST"
    DROP_EXPIRED_LEASE = "DROP_EXPIRED_LEASE"
    DROP_OUT_OF_BOUNDS = "DROP_OUT_OF_BOUNDS"
    DROP_MISSING_CONTEXT = "DROP_MISSING_CONTEXT"
    DROP_MISSING_PREREQUISITE = "DROP_MISSING_PREREQUISITE"
    DROP_UNKNOWN_TEMPLATE = "DROP_UNKNOWN_TEMPLATE"
    DROP_UNKNOWN_SLOT = "DROP_UNKNOWN_SLOT"
    DROP_UNKNOWN_ACTION = "DROP_UNKNOWN_ACTION"
    DROP_INVALID_FRAME = "DROP_INVALID_FRAME"
    DROP_UNSUPPORTED_OPCODE = "DROP_UNSUPPORTED_OPCODE"


@dataclass(frozen=True)
class ApplyResult:
    reason: ApplyReason
    opcode: int | None = None
    node_id: int | None = None
    page_id: int | None = None
    slot_id: int | None = None
    value: Any = None
    detail: str = ""

    @property
    def applied(self) -> bool:
        return self.reason is ApplyReason.APPLIED


@dataclass
class PeerLease:
    node_id: int
    table_hash: int | None
    expires_at_ms: int
    last_keyframe: dict | None = None


@dataclass
class PageLease:
    node_id: int
    page_id: int
    template_id: int
    expires_at_ms: int
    slots: dict[int, str] = field(default_factory=dict)


@dataclass
class Template:
    slots: set[int]
    actions: set[int]


class StateEngine:
    """Deterministic admission gate; peer_id is required for identity-less frames."""

    def __init__(self, anchors_bin: bytes, peer_lease_ms: int = 45_000,
                 page_lease_ms: int = 60_000):
        if not anchors_bin or len(anchors_bin) % 8:
            raise ValueError("anchors.bin must contain whole 8-byte records")
        if peer_lease_ms <= 0 or page_lease_ms <= 0:
            raise ValueError("lease durations must be positive")
        self.anchor_hash = codec.anchors_crc32(bytes(anchors_bin))
        self.anchors = [
            (int.from_bytes(anchors_bin[i:i+4], "big", signed=True),
             int.from_bytes(anchors_bin[i+4:i+8], "big", signed=True))
            for i in range(0, len(anchors_bin), 8)
        ]
        self.peer_lease_ms = int(peer_lease_ms)
        self.page_lease_ms = int(page_lease_ms)
        self.peers: dict[int, PeerLease] = {}
        self.pages: dict[tuple[int, int], PageLease] = {}
        self.templates: dict[int, Template] = {}
        self.fax: dict[int, bytearray] = {}
        self.gps: dict[int, tuple[int, int, int]] = {}
        self.counters: dict[str, int] = {}

    @staticmethod
    def _valid_node(node: int) -> bool:
        return 1 <= node <= 0xFFFE

    def register_template(self, template_id: int, slots=(), actions=()) -> None:
        if not 0 <= int(template_id) <= 255:
            raise ValueError("template_id must fit u8")
        slot_set, action_set = set(map(int, slots)), set(map(int, actions))
        if any(not 1 <= x <= 255 for x in slot_set | action_set):
            raise ValueError("slot/action IDs must be in 1..255")
        self.templates[int(template_id)] = Template(slot_set, action_set)

    def install_fax_baseline(self, peer_id: int, baseline: bytes) -> None:
        if not self._valid_node(int(peer_id)):
            raise ValueError("peer_id must be a non-reserved node ID")
        if len(baseline) != 600:
            raise ValueError("80x60 1bpp baseline must be exactly 600 bytes")
        self.fax[int(peer_id)] = bytearray(baseline)

    def expire(self, now_ms: int) -> dict[str, list]:
        """Purge leases at the exact expiry boundary; return removed identities."""
        stale_peers = [n for n, p in self.peers.items() if now_ms >= p.expires_at_ms]
        stale_pages = [k for k, p in self.pages.items() if now_ms >= p.expires_at_ms]
        for node in stale_peers:
            del self.peers[node]
            self.fax.pop(node, None)
        for key in stale_pages:
            del self.pages[key]
        return {"peers": stale_peers, "pages": stale_pages}

    def _result(self, reason: ApplyReason, op: int | None = None, **kwargs) -> ApplyResult:
        key = reason.value
        self.counters[key] = self.counters.get(key, 0) + 1
        return ApplyResult(reason=reason, opcode=op, **kwargs)

    def apply(self, frame: bytes, now_ms: int, peer_id: int | None = None) -> ApplyResult:
        self.expire(now_ms)
        decoded = codec.decode(frame, strict=False)
        if decoded is None:
            return self._result(ApplyReason.DROP_INVALID_FRAME)
        op = decoded["opcode"]

        if op == codec.OP_HELLO:
            node = decoded["node_id"]
            if not self._valid_node(node):
                return self._result(ApplyReason.DROP_BAD_ID, op, node_id=node)
            self.peers[node] = PeerLease(node, decoded["table_hash"],
                                         now_ms + self.peer_lease_ms)
            return self._result(ApplyReason.APPLIED, op, node_id=node,
                                value={"table_match": decoded["table_hash"] == self.anchor_hash})

        if op == codec.OP_KEYFRAME:
            node = decoded["node_id"]
            if not self._valid_node(node):
                return self._result(ApplyReason.DROP_BAD_ID, op, node_id=node)
            current = self.peers.get(node)
            table_hash = current.table_hash if current else None
            self.peers[node] = PeerLease(node, table_hash,
                                         now_ms + self.peer_lease_ms,
                                         last_keyframe=decoded)
            point = (decoded["lat_e7"], decoded["lon_e7"], decoded["tick"])
            self.gps[node] = point
            return self._result(ApplyReason.APPLIED, op, node_id=node, value=point)

        if op in (codec.OP_TABLE_PTR, codec.OP_FAX_DELTA):
            if peer_id is None or not self._valid_node(int(peer_id)):
                return self._result(ApplyReason.DROP_MISSING_CONTEXT, op)
            peer = self.peers.get(int(peer_id))
            if peer is None:
                return self._result(ApplyReason.DROP_EXPIRED_LEASE, op, node_id=int(peer_id))
            if op == codec.OP_TABLE_PTR:
                if peer.table_hash != self.anchor_hash:
                    return self._result(ApplyReason.DROP_HASH_MISMATCH, op, node_id=peer.node_id)
                idx = decoded["anchor_idx"]
                if idx >= len(self.anchors):
                    return self._result(ApplyReason.DROP_OUT_OF_BOUNDS, op, node_id=peer.node_id)
                lat, lon = self.anchors[idx]
                lat += decoded["dy_i16"]
                lon += decoded["dx_i16"]
                if not -900000000 <= lat <= 900000000 or not -1800000000 <= lon <= 1800000000:
                    return self._result(ApplyReason.DROP_OUT_OF_BOUNDS, op, node_id=peer.node_id)
                peer.expires_at_ms = now_ms + self.peer_lease_ms
                point = (lat, lon, decoded["state_id"])
                self.gps[peer.node_id] = point
                return self._result(ApplyReason.APPLIED, op, node_id=peer.node_id, value=point)
            baseline = self.fax.get(peer.node_id)
            if baseline is None:
                return self._result(ApplyReason.DROP_MISSING_PREREQUISITE, op, node_id=peer.node_id,
                                    detail="FAX baseline not installed")
            row = decoded["row_y"]
            if row >= 60:
                return self._result(ApplyReason.DROP_OUT_OF_BOUNDS, op, node_id=peer.node_id)
            start = row * 10
            for i, byte in enumerate(decoded["xor_mask"]):
                baseline[start + i] ^= byte
            peer.expires_at_ms = now_ms + self.peer_lease_ms
            return self._result(ApplyReason.APPLIED, op, node_id=peer.node_id, value=bytes(baseline))

        if op == codec.OP_WEB_OPEN:
            node, page, tpl = decoded["node_id"], decoded["page_id"], decoded["tpl_id"]
            if not self._valid_node(node) or page == 0:
                return self._result(ApplyReason.DROP_BAD_ID, op, node_id=node, page_id=page)
            if tpl not in self.templates:
                return self._result(ApplyReason.DROP_UNKNOWN_TEMPLATE, op, node_id=node, page_id=page)
            key = (node, page)
            self.pages[key] = PageLease(node, page, tpl, now_ms + self.page_lease_ms)
            return self._result(ApplyReason.APPLIED, op, node_id=node, page_id=page)

        if op in (codec.OP_WEB_PATCH_EX, codec.OP_WEB_PATCH):
            if op == codec.OP_WEB_PATCH_EX:
                node, page, slot = decoded["node_id"], decoded["page_id"], decoded["slot_id"]
                if not self._valid_node(node) or page == 0 or slot == 0:
                    return self._result(ApplyReason.DROP_BAD_ID, op, node_id=node, page_id=page, slot_id=slot)
                entry = self.pages.get((node, page))
            else:
                page, slot = decoded["page_id"], decoded["slot_id"]
                if page == 0 or slot == 0:
                    return self._result(ApplyReason.DROP_BAD_ID, op, page_id=page, slot_id=slot)
                matches = [p for p in self.pages.values() if p.page_id == page]
                if len(matches) != 1:
                    return self._result(ApplyReason.DROP_AMBIGUOUS_HOST, op, page_id=page, slot_id=slot)
                entry = matches[0]
                node = entry.node_id
            if entry is None:
                return self._result(ApplyReason.DROP_EXPIRED_LEASE, op, node_id=node, page_id=page, slot_id=slot)
            template = self.templates.get(entry.template_id)
            if template is None or slot not in template.slots:
                return self._result(ApplyReason.DROP_UNKNOWN_SLOT, op, node_id=node, page_id=page, slot_id=slot)
            raw = decoded["utf8_bytes"].split(bytes((0,)), 1)[0]
            try:
                value = raw.decode("utf-8", errors="strict")
            except UnicodeDecodeError:
                return self._result(ApplyReason.DROP_OUT_OF_BOUNDS, op, node_id=node, page_id=page,
                                    slot_id=slot, detail="invalid UTF-8 fragment")
            entry.slots[slot] = value
            entry.expires_at_ms = now_ms + self.page_lease_ms
            return self._result(ApplyReason.APPLIED, op, node_id=node, page_id=page,
                                slot_id=slot, value=value)

        if op == codec.OP_WEB_ACTION:
            page, action = decoded["page_id"], decoded["btn_id"]
            if page == 0 or action == 0:
                return self._result(ApplyReason.DROP_BAD_ID, op, page_id=page)
            matches = [p for p in self.pages.values() if p.page_id == page]
            if len(matches) != 1:
                return self._result(ApplyReason.DROP_AMBIGUOUS_HOST, op, page_id=page)
            entry = matches[0]
            template = self.templates.get(entry.template_id)
            if template is None or action not in template.actions:
                return self._result(ApplyReason.DROP_UNKNOWN_ACTION, op, node_id=entry.node_id, page_id=page)
            return self._result(ApplyReason.APPLIED, op, node_id=entry.node_id, page_id=page,
                                value={"action_id": action, "sender_id": decoded["sender_id"],
                                       "args": decoded["arg_bytes"]})

        return self._result(ApplyReason.DROP_UNSUPPORTED_OPCODE, op)
