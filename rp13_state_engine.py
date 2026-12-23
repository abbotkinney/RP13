"""Deterministic RP-13 receiver admission engine (RFC0001 Section 10)."""
from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Any

import rp13_codec as codec


class ApplyResult(str, Enum):
    APPLIED = "APPLIED"
    DROP_MALFORMED = "DROP_MALFORMED"
    DROP_BAD_ID = "DROP_BAD_ID"
    DROP_AMBIGUOUS_HOST = "DROP_AMBIGUOUS_HOST"
    DROP_PREREQ_MISMATCH = "DROP_PREREQ_MISMATCH"
    DROP_OUT_OF_BOUNDS = "DROP_OUT_OF_BOUNDS"
    DROP_EXPIRED_LEASE = "DROP_EXPIRED_LEASE"


@dataclass(frozen=True)
class ApplyOutcome:
    reason: ApplyResult
    opcode: int | None = None
    node_id: int | None = None
    page_id: int | None = None
    slot_id: int | None = None
    value: Any = None
    detail: str = ""

    @property
    def applied(self) -> bool:
        return self.reason is ApplyResult.APPLIED


@dataclass
class PeerLease:
    node_id: int
    table_hash: int
    expires_at_ms: int
    caps_mask: int = 0
    hello_expires_at_ms: int | None = None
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
    slot_encodings: dict[int, str] = field(default_factory=dict)
    dictionary_id: str | None = None
    action_profiles: dict[int, str] = field(default_factory=dict)


class StateEngine:
    """Stateful receiver. Call apply() with a platform monotonic timestamp in ms."""

    FB_HEIGHT = 60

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
        self.dictionaries: dict[str, Any] = {}
        self.bundle_expansions: dict[tuple[int, int], tuple[int, dict]] = {}
        self.anycast_services: set[int] = set()
        self.fax: dict[int, bytearray] = {}
        self.gps: dict[int, tuple[int, int, int]] = {}
        self.counters: dict[str, int] = {}
        self._expired_peers: set[int] = set()
        self._expired_pages: set[tuple[int, int]] = set()

    @staticmethod
    def _valid_node(node: int) -> bool:
        return 1 <= node <= 0xFFFE

    def register_anycast_service(self, service_id: int) -> None:
        if isinstance(service_id, bool) or not isinstance(service_id, int) or not 0xFF00 <= service_id <= 0xFFFE:
            raise ValueError("Anycast service ID must be in 0xFF00..0xFFFE")
        self.anycast_services.add(service_id)

    def register_dictionary(self, dictionary_id: str, dictionary) -> None:
        if not isinstance(dictionary_id, str) or not dictionary_id:
            raise ValueError("dictionary_id must be a non-empty deployment-local string")
        self.dictionaries[dictionary_id] = dictionary

    def register_template(self, template_id: int, slots=(), actions=(),
                          slot_encodings=None, dictionary_id: str | None = None,
                          action_profiles=None) -> None:
        if not 0 <= int(template_id) <= 255:
            raise ValueError("template_id must fit u8")
        slot_set, action_set = set(map(int, slots)), set(map(int, actions))
        if any(not 1 <= x <= 255 for x in slot_set | action_set):
            raise ValueError("slot/action IDs must be in 1..255")
        encodings = {int(k): str(v) for k, v in (slot_encodings or {}).items()}
        if not set(encodings).issubset(slot_set):
            raise ValueError("slot_encodings may only name registered slots")
        if any(value not in ("utf8", "utf8-literal", "atom-sentinel-v1", "atom-bundle-64x-v1") for value in encodings.values()):
            raise ValueError("unsupported slot encoding")
        if any(value in ("atom-sentinel-v1", "atom-bundle-64x-v1") for value in encodings.values()) and not dictionary_id:
            raise ValueError("atom-encoded slots require a dictionary_id")
        profiles = {int(k): str(v) for k, v in (action_profiles or {}).items()}
        if not set(profiles).issubset(action_set):
            raise ValueError("action_profiles may only name registered actions")
        if any(value not in ("opaque-arg-v1", "anycast-action-v1") for value in profiles.values()):
            raise ValueError("unsupported action profile")
        self.templates[int(template_id)] = Template(slot_set, action_set, encodings, dictionary_id, profiles)

    def register_bundle_expansion(self, template_id: int, slot_id: int,
                                  expansion_table: dict, min_dict_version: int = 2) -> None:
        """Provision a complete deterministic 64-entry variant/token lookup table.

        Each variant maps token tuples to a dict of target_slot -> string value.
        The table is data, not executable callbacks, so its mapping is deterministic.
        """
        template = self.templates.get(int(template_id))
        if template is None or template.slot_encodings.get(int(slot_id)) != "atom-bundle-64x-v1":
            raise ValueError("target slot must be registered as atom-bundle-64x-v1")
        if set(expansion_table) != set(range(64)):
            raise ValueError("expansion table must define every variant 0..63")
        normalized = {}
        for variant, mappings in expansion_table.items():
            if not isinstance(mappings, dict):
                raise ValueError("each variant must map token tuples to slot-update maps")
            variant_map = {}
            for token_tuple, updates in mappings.items():
                key = tuple(token_tuple)
                if not 1 <= len(key) <= 3 or not all(isinstance(x, str) for x in key):
                    raise ValueError("expansion token keys must contain one to three strings")
                if not isinstance(updates, dict) or not updates or len(updates) > 16:
                    raise ValueError("expansion updates must contain 1..16 slot writes")
                for target, value in updates.items():
                    if (not isinstance(target, int) or target not in template.slots or
                            not isinstance(value, str) or len(value.encode("utf-8", errors="strict")) > 63):
                        raise ValueError("expansion target/value violates template bounds")
                variant_map[key] = dict(updates)
            normalized[int(variant)] = variant_map
        if not 2 <= int(min_dict_version) <= 255:
            raise ValueError("atom-bundle-64x-v1 min_dict_version must be in 2..255")
        self.bundle_expansions[(int(template_id), int(slot_id))] = (
            int(min_dict_version), normalized)

    def install_fax_baseline(self, peer_id: int, baseline: bytes) -> None:
        if not self._valid_node(int(peer_id)):
            raise ValueError("peer_id must be a non-reserved node ID")
        if len(baseline) != 600:
            raise ValueError("80x60 1bpp baseline must be exactly 600 bytes")
        self.fax[int(peer_id)] = bytearray(baseline)

    def expire(self, now_ms: int) -> dict[str, list]:
        """Purge at the exact expiry boundary before any attribution/counting."""
        stale_peers = [n for n, p in self.peers.items() if now_ms >= p.expires_at_ms]
        stale_pages = [k for k, p in self.pages.items() if now_ms >= p.expires_at_ms]
        for node in stale_peers:
            del self.peers[node]
            self._expired_peers.add(node)
            self.fax.pop(node, None)
        for key in stale_pages:
            del self.pages[key]
            self._expired_pages.add(key)
        return {"peers": stale_peers, "pages": stale_pages}

    def _result(self, reason: ApplyResult, op: int | None = None, **kwargs) -> ApplyOutcome:
        self.counters[reason.value] = self.counters.get(reason.value, 0) + 1
        return ApplyOutcome(reason=reason, opcode=op, **kwargs)

    def state_digest(self) -> dict:
        """Return a deterministic, JSON-safe snapshot for conformance vectors."""
        return {
            "peer_table": [
                {"node_id": p.node_id, "table_hash": p.table_hash,
                 "expires_at_ms": p.expires_at_ms,
                 "hello_expires_at_ms": p.hello_expires_at_ms}
                for p in sorted(self.peers.values(), key=lambda item: item.node_id)
            ],
            "web_directory": [
                {"node_id": p.node_id, "page_id": p.page_id,
                 "template_id": p.template_id, "expires_at_ms": p.expires_at_ms,
                 "slots": {str(k): v for k, v in sorted(p.slots.items())}}
                for p in sorted(self.pages.values(), key=lambda item: (item.node_id, item.page_id))
            ],
            "framebuffer": [
                {"node_id": node, "hex": bytes(buf).hex()}
                for node, buf in sorted(self.fax.items())
            ],
            "gps": [
                {"node_id": node, "lat_e7": point[0], "lon_e7": point[1],
                 "state_id": point[2]}
                for node, point in sorted(self.gps.items())
            ],
        }

    def apply_frame(self, frame: bytes, now_ms: int, peer_ctx=None) -> ApplyOutcome:
        """Preferred adapter API; peer_ctx may be a node ID or {'node_id': ID}."""
        if isinstance(peer_ctx, dict):
            peer_id = peer_ctx.get("node_id")
        elif peer_ctx is None or isinstance(peer_ctx, int):
            peer_id = peer_ctx
        else:
            peer_id = getattr(peer_ctx, "node_id", None)
        return self.apply(frame, now_ms, peer_id=peer_id)

    def apply(self, frame: bytes, now_ms: int, peer_id: int | None = None) -> ApplyOutcome:
        # Frame Validation precedes all state-dependent gates.
        if not isinstance(frame, (bytes, bytearray)) or len(frame) != codec.FRAME_SIZE:
            return self._result(ApplyResult.DROP_MALFORMED)
        decoded = codec.decode(bytes(frame), strict=False)
        if decoded is None:
            return self._result(ApplyResult.DROP_MALFORMED)
        op = decoded["opcode"]

        # Expiry purge is required before directory host counts / attribution.
        self.expire(now_ms)

        # Gate 1 — Identity and attribution.
        explicit_node = decoded.get("node_id")
        if explicit_node is not None and not self._valid_node(explicit_node):
            return self._result(ApplyResult.DROP_BAD_ID, op, node_id=explicit_node)

        if op == codec.OP_WEB_ACTION and decoded["sender_id"] in (0, 0xFFFF):
            return self._result(ApplyResult.DROP_BAD_ID, op,
                                node_id=decoded["sender_id"], page_id=decoded["page_id"])
        if op == codec.OP_WEB_ACTION and peer_id is not None and int(peer_id) != decoded["sender_id"]:
            return self._result(ApplyResult.DROP_BAD_ID, op,
                                node_id=decoded["sender_id"], page_id=decoded["page_id"],
                                detail="WEB_ACTION sender does not match authenticated peer")

        if op in (codec.OP_WEB_OPEN, codec.OP_WEB_PATCH, codec.OP_WEB_ACTION,
                  codec.OP_WEB_PATCH_EX):
            page = decoded["page_id"]
            if page == 0:
                return self._result(ApplyResult.DROP_BAD_ID, op, page_id=page)
            if op in (codec.OP_WEB_PATCH, codec.OP_WEB_PATCH_EX) and decoded["slot_id"] == 0:
                return self._result(ApplyResult.DROP_BAD_ID, op, page_id=page,
                                    slot_id=decoded["slot_id"])
            if op == codec.OP_WEB_ACTION and decoded["btn_id"] == 0:
                return self._result(ApplyResult.DROP_BAD_ID, op, page_id=page)

        bound_peer = None
        if op in (codec.OP_TABLE_PTR, codec.OP_FAX_DELTA):
            if peer_id is None or not self._valid_node(int(peer_id)):
                return self._result(ApplyResult.DROP_AMBIGUOUS_HOST, op)
            bound_peer = self.peers.get(int(peer_id))
            if bound_peer is None:
                if int(peer_id) in self._expired_peers:
                    return self._result(ApplyResult.DROP_EXPIRED_LEASE, op,
                                        node_id=int(peer_id))
                return self._result(ApplyResult.DROP_AMBIGUOUS_HOST, op)

        page_entry = None
        if op == codec.OP_WEB_PATCH:
            matches = [p for p in self.pages.values() if p.page_id == page]
            if len(matches) != 1:
                return self._result(ApplyResult.DROP_AMBIGUOUS_HOST, op, page_id=page)
            page_entry = matches[0]
        elif op == codec.OP_WEB_ACTION:
            matches = [p for p in self.pages.values() if p.page_id == page]
            if len(matches) > 1:
                return self._result(ApplyResult.DROP_AMBIGUOUS_HOST, op, page_id=page)
            if not matches:
                expired_match = any(key[1] == page for key in self._expired_pages)
                reason = (ApplyResult.DROP_EXPIRED_LEASE if expired_match
                          else ApplyResult.DROP_PREREQ_MISMATCH)
                return self._result(reason, op, page_id=page)
            page_entry = matches[0]
        elif op == codec.OP_WEB_PATCH_EX:
            page_entry = self.pages.get((decoded["node_id"], page))
            if page_entry is None:
                reason = (ApplyResult.DROP_EXPIRED_LEASE
                          if (decoded["node_id"], page) in self._expired_pages
                          else ApplyResult.DROP_PREREQ_MISMATCH)
                return self._result(reason, op, node_id=decoded["node_id"], page_id=page)

        # Gate 2 — Prerequisites and bounds.
        if op == codec.OP_TABLE_PTR:
            if (bound_peer.hello_expires_at_ms is None or now_ms >= bound_peer.hello_expires_at_ms
                    or bound_peer.table_hash == 0 or bound_peer.table_hash != self.anchor_hash):
                return self._result(ApplyResult.DROP_PREREQ_MISMATCH, op,
                                    node_id=bound_peer.node_id)
            idx = decoded["anchor_idx"]
            if idx >= len(self.anchors):
                return self._result(ApplyResult.DROP_OUT_OF_BOUNDS, op,
                                    node_id=bound_peer.node_id)
        elif op == codec.OP_FAX_DELTA:
            if not (bound_peer.caps_mask & codec.CAP_FAX):
                return self._result(ApplyResult.DROP_PREREQ_MISMATCH, op,
                                    node_id=bound_peer.node_id,
                                    detail="peer did not advertise FAX capability")
            if self.fax.get(bound_peer.node_id) is None:
                return self._result(ApplyResult.DROP_PREREQ_MISMATCH, op,
                                    node_id=bound_peer.node_id,
                                    detail="FAX baseline not installed")
            if decoded["row_y"] >= self.FB_HEIGHT:
                return self._result(ApplyResult.DROP_OUT_OF_BOUNDS, op,
                                    node_id=bound_peer.node_id)
        elif op in (codec.OP_WEB_PATCH, codec.OP_WEB_PATCH_EX, codec.OP_WEB_ACTION):
            if page_entry is None:
                return self._result(ApplyResult.DROP_PREREQ_MISMATCH, op,
                                    node_id=explicit_node, page_id=page)
            template = self.templates.get(page_entry.template_id)
            if template is None:
                return self._result(ApplyResult.DROP_PREREQ_MISMATCH, op,
                                    node_id=page_entry.node_id, page_id=page,
                                    detail="template prerequisite unavailable")
            if op in (codec.OP_WEB_PATCH, codec.OP_WEB_PATCH_EX):
                if decoded["slot_id"] not in template.slots:
                    return self._result(ApplyResult.DROP_PREREQ_MISMATCH, op,
                                        node_id=page_entry.node_id, page_id=page,
                                        slot_id=decoded["slot_id"],
                                        detail="slot not registered by template")
            elif decoded["btn_id"] not in template.actions:
                return self._result(ApplyResult.DROP_PREREQ_MISMATCH, op,
                                    node_id=page_entry.node_id, page_id=page,
                                    detail="action not registered by template")
            else:
                action_profile = template.action_profiles.get(decoded["btn_id"], "opaque-arg-v1")
                if action_profile == "anycast-action-v1":
                    if not 1 <= decoded["sender_id"] <= 0xFEFF:
                        return self._result(ApplyResult.DROP_BAD_ID, op,
                                            node_id=decoded["sender_id"], page_id=page,
                                            detail="Anycast sender must be a unicast node ID")
                    anycast_dst = int.from_bytes(decoded["arg_bytes"][:2], "big")
                    if not 0xFF00 <= anycast_dst <= 0xFFFE:
                        return self._result(ApplyResult.DROP_BAD_ID, op,
                                            node_id=decoded["sender_id"], page_id=page,
                                            detail="Anycast destination is outside the service-ID range")
                    if anycast_dst not in self.anycast_services:
                        return self._result(ApplyResult.DROP_PREREQ_MISMATCH, op,
                                            node_id=decoded["sender_id"], page_id=page,
                                            detail="no local Anycast service handler is registered")

        # Gate 3 — Lease validation and mutation. Only establishment frames renew.
        if op == codec.OP_HELLO:
            node = decoded["node_id"]
            self.peers[node] = PeerLease(node, decoded["table_hash"],
                                         now_ms + self.peer_lease_ms,
                                         caps_mask=decoded["caps_mask"],
                                         hello_expires_at_ms=now_ms + self.peer_lease_ms)
            # A FAX-capable peer starts from a deterministic blank baseline.
            # Never overwrite a baseline explicitly installed by the host.
            if decoded["caps_mask"] & codec.CAP_FAX:
                if node not in self.fax:
                    self.fax[node] = bytearray(600)
            else:
                self.fax.pop(node, None)
            self._expired_peers.discard(node)
            return self._result(ApplyResult.APPLIED, op, node_id=node,
                                value={"table_match": decoded["table_hash"] == self.anchor_hash})

        if op == codec.OP_KEYFRAME:
            node = decoded["node_id"]
            previous = self.peers.get(node)
            table_hash = previous.table_hash if previous else 0
            hello_expiry = previous.hello_expires_at_ms if previous else None
            caps_mask = previous.caps_mask if previous else 0
            self.peers[node] = PeerLease(node, table_hash, now_ms + self.peer_lease_ms,
                                         caps_mask=caps_mask,
                                         hello_expires_at_ms=hello_expiry,
                                         last_keyframe=decoded)
            self._expired_peers.discard(node)
            point = (decoded["lat_e7"], decoded["lon_e7"], decoded["tick"])
            self.gps[node] = point
            return self._result(ApplyResult.APPLIED, op, node_id=node, value=point)

        if op == codec.OP_WEB_OPEN:
            node, page, template_id = decoded["node_id"], decoded["page_id"], decoded["tpl_id"]
            if template_id not in self.templates:
                return self._result(ApplyResult.DROP_PREREQ_MISMATCH, op,
                                    node_id=node, page_id=page,
                                    detail="template not installed")
            self.pages[(node, page)] = PageLease(node, page, template_id,
                                                 now_ms + self.page_lease_ms)
            self._expired_pages.discard((node, page))
            return self._result(ApplyResult.APPLIED, op, node_id=node, page_id=page)

        if op == codec.OP_TABLE_PTR:
            lat, lon = self.anchors[decoded["anchor_idx"]]
            lat += decoded["dy_i16"]
            lon += decoded["dx_i16"]
            if not -900000000 <= lat <= 900000000 or not -1800000000 <= lon <= 1800000000:
                return self._result(ApplyResult.DROP_OUT_OF_BOUNDS, op,
                                    node_id=bound_peer.node_id)
            point = (lat, lon, decoded["state_id"])
            self.gps[bound_peer.node_id] = point
            return self._result(ApplyResult.APPLIED, op, node_id=bound_peer.node_id,
                                value=point)

        if op == codec.OP_FAX_DELTA:
            baseline = self.fax[bound_peer.node_id]
            start = decoded["row_y"] * 10
            for i, byte in enumerate(decoded["xor_mask"]):
                baseline[start + i] ^= byte
            return self._result(ApplyResult.APPLIED, op, node_id=bound_peer.node_id,
                                value=bytes(baseline))

        if op in (codec.OP_WEB_PATCH, codec.OP_WEB_PATCH_EX):
            # 0x23 renews the page lease; legacy 0x21 is a non-renewing delta.
            template = self.templates[page_entry.template_id]
            slot_id = decoded["slot_id"]
            slot_encoding = template.slot_encodings.get(slot_id, "utf8")
            bundle_committed = False
            if slot_encoding == "utf8-literal" or slot_encoding == "utf8":
                raw = decoded["utf8_bytes"].split(bytes((0,)), 1)[0]
                try:
                    value = raw.decode("utf-8", errors="strict")
                except UnicodeDecodeError:
                    return self._result(ApplyResult.DROP_MALFORMED, op,
                                        node_id=page_entry.node_id, page_id=page,
                                        slot_id=slot_id, detail="invalid UTF-8 literal slot")
                if value.startswith("\\xff"):
                    return self._result(ApplyResult.DROP_MALFORMED, op,
                                        node_id=page_entry.node_id, page_id=page,
                                        slot_id=slot_id, detail="0xFF is not valid literal profile data")
            elif slot_encoding == "atom-sentinel-v1":
                dictionary = self.dictionaries.get(template.dictionary_id)
                if dictionary is None:
                    return self._result(ApplyResult.DROP_PREREQ_MISMATCH, op,
                                        node_id=page_entry.node_id, page_id=page,
                                        slot_id=slot_id, detail="local atom dictionary unavailable")
                try:
                    value = dictionary.decode_slot(decoded["utf8_bytes"])
                except ValueError:
                    return self._result(ApplyResult.DROP_PREREQ_MISMATCH, op,
                                        node_id=page_entry.node_id, page_id=page,
                                        slot_id=slot_id, detail="atom-sentinel-v1 mismatch")
            elif slot_encoding == "atom-bundle-64x-v1":
                dictionary = self.dictionaries.get(template.dictionary_id)
                expansion = self.bundle_expansions.get((page_entry.template_id, slot_id))
                if dictionary is None or expansion is None:
                    return self._result(ApplyResult.DROP_PREREQ_MISMATCH, op,
                                        node_id=page_entry.node_id, page_id=page,
                                        slot_id=slot_id, detail="64x profile assets unavailable")
                min_version, table = expansion
                try:
                    variant, tokens = dictionary.decode_bundle_64x(
                        decoded["utf8_bytes"], min_dict_version=min_version)
                    staged = table[variant].get(tuple(tokens))
                    if not isinstance(staged, dict) or not staged or len(staged) > 16:
                        raise ValueError("64x expansion tuple is not provisioned or exceeds write bound")
                    validated = {}
                    for target_slot, target_value in staged.items():
                        if (not isinstance(target_slot, int) or
                                target_slot not in template.slots or
                                not isinstance(target_value, str)):
                            raise ValueError("64x expansion contains an invalid target")
                        if len(target_value.encode("utf-8", errors="strict")) > 63:
                            raise ValueError("64x expansion value exceeds 63 UTF-8 bytes")
                        validated[target_slot] = target_value
                except (UnicodeDecodeError, ValueError, KeyError, TypeError):
                    return self._result(ApplyResult.DROP_PREREQ_MISMATCH, op,
                                        node_id=page_entry.node_id, page_id=page,
                                        slot_id=slot_id, detail="64x bundle/expansion prerequisite mismatch")
                # All atoms, table lookup, targets and values are validated.
                # Commit every expansion output together; do not write metadata
                # into the selector slot after the bundle has been committed.
                page_entry.slots.update(validated)
                value = {"variant_64": variant, "tokens": tokens, "updates": validated}
                bundle_committed = True
            else:
                return self._result(ApplyResult.DROP_PREREQ_MISMATCH, op,
                                    node_id=page_entry.node_id, page_id=page,
                                    slot_id=slot_id, detail="unsupported locally provisioned slot profile")
            if not bundle_committed:
                page_entry.slots[slot_id] = value
            if op == codec.OP_WEB_PATCH_EX:
                page_entry.expires_at_ms = now_ms + self.page_lease_ms
            return self._result(ApplyResult.APPLIED, op, node_id=page_entry.node_id,
                                page_id=page, slot_id=decoded["slot_id"], value=value)

        if op == codec.OP_WEB_ACTION:
            template = self.templates[page_entry.template_id]
            action_profile = template.action_profiles.get(decoded["btn_id"], "opaque-arg-v1")
            if action_profile == "anycast-action-v1":
                value = {
                    "action_profile": action_profile,
                    "action_id": decoded["btn_id"],
                    "sender_id": decoded["sender_id"],
                    "anycast_dst_id": int.from_bytes(decoded["arg_bytes"][:2], "big"),
                    "sub_arg": decoded["arg_bytes"][2:8],
                }
            else:
                value = {
                    "action_profile": "opaque-arg-v1",
                    "action_id": decoded["btn_id"],
                    "sender_id": decoded["sender_id"],
                    "args": decoded["arg_bytes"],
                }
            return self._result(ApplyResult.APPLIED, op, node_id=page_entry.node_id,
                                page_id=page, value=value)

        return self._result(ApplyResult.DROP_MALFORMED, op)
