"""Bluetooth fax: a self-hydrating broadcast carousel of canonical RP-13 frames.

Broadcast radio has no return path, so the receiver can't ask for a missing row.
Teletext and weather fax solved this the same way: keep cycling the whole page.
BlueBox does that with BLE legacy advertisements, one RP-13 frame per advert:

  advert payload (<= 31 bytes):
    len 0x02, type 0x01, flags 0x06                     3 B
    len 0x16, type 0xFF, company 0xFFFF (test only)     4 B
    magic 'BX' (2) | page (1) | seq (1) | RP-13 (13) | crc16 (2)   18 B
                                                    total 25 B

A carousel is one image: HELLO + 60 FAX_DELTA rows (zero-baseline snapshot).
The receiver keeps every distinct (page, row) it has heard, ignores repeats, and
hydrates itself: as soon as it holds HELLO + all 60 rows for one page it rebuilds
the 600-byte image through the reference engine. Loss only costs time.

Company ID 0xFFFF is reserved for testing by the Bluetooth SIG; a real deployment
needs its own. This module builds and parses adverts and simulates loss; it does not
touch a radio. On-air behaviour is untested.
"""
from __future__ import annotations

import random
import struct

from . import _VENDOR  # noqa: F401
import rp13_codec as codec
from .switchboard import Receiver, ROWS, ROW_BYTES, FB_BYTES

MAGIC = b"BX"
COMPANY_TEST = 0xFFFF


def crc16(data: bytes) -> int:
    crc = 0xFFFF
    for b in data:
        crc ^= b << 8
        for _ in range(8):
            crc = ((crc << 1) ^ 0x1021) & 0xFFFF if crc & 0x8000 else (crc << 1) & 0xFFFF
    return crc


def advert(frame: bytes, page: int, seq: int) -> bytes:
    if len(frame) != 13:
        raise ValueError("RP-13 frame must be 13 bytes")
    body = MAGIC + bytes([page & 0xFF, seq & 0xFF]) + frame
    body += struct.pack(">H", crc16(body))
    mfg = struct.pack("<H", COMPANY_TEST) + body
    out = bytes([0x02, 0x01, 0x06, len(mfg) + 1, 0xFF]) + mfg
    assert len(out) <= 31
    return out


def parse_advert(adv: bytes):
    """Return (page, seq, frame) or None. Never raises on garbage."""
    i = 0
    while i + 1 < len(adv):
        ln = adv[i]
        if ln == 0 or i + 1 + ln > len(adv):
            return None
        typ, data = adv[i + 1], adv[i + 2:i + 1 + ln]
        if typ == 0xFF and len(data) == 2 + 2 + 2 + 13 + 2 and struct.unpack("<H", data[:2])[0] == COMPANY_TEST:
            body = data[2:]
            if body[:2] != MAGIC or crc16(body[:-2]) != struct.unpack(">H", body[-2:])[0]:
                return None
            return body[2], body[3], bytes(body[4:17])
        i += 1 + ln
    return None


def carousel(node_id: int, anchors_hash: int, image: bytes, page: int, caps: int = codec.CAP_FAX):
    image = bytes(image)
    if len(image) != FB_BYTES:
        raise ValueError("image must be 600 bytes")
    frames = [codec.pack_hello(node_id, caps, anchors_hash, 0)]
    frames += [codec.pack_fax_delta(r, image[r * ROW_BYTES:(r + 1) * ROW_BYTES]) for r in range(ROWS)]
    return [advert(f, page, i) for i, f in enumerate(frames)]


class Hydrator:
    """Collects carousel adverts until a page is complete, then admits it."""

    def __init__(self, anchors_bin: bytes):
        self.rx = Receiver(anchors_bin)
        self.pages: dict[tuple, dict] = {}
        self.done: dict[tuple, bytes] = {}
        self.heard = self.useful = 0

    def hear(self, adv: bytes, *, now_ms: int, sender_hint: int | None = None):
        self.heard += 1
        p = parse_advert(adv)
        if p is None:
            return None
        page, seq, frame = p
        d = codec.decode(frame, strict=False)
        if d is None:
            return None
        if d["opcode"] == codec.OP_HELLO:
            node = d["node_id"]
            key = (node, page)
        else:
            if sender_hint is None:
                cands = [k for k in self.pages if k[1] == page and k not in self.done]
                if len(cands) != 1:
                    return None
                key = cands[0]
            else:
                key = (sender_hint, page)
        if key in self.done:
            return None
        slot = self.pages.setdefault(key, {"hello": None, "rows": {}})
        if d["opcode"] == codec.OP_HELLO:
            if slot["hello"] is None:
                slot["hello"] = frame; self.useful += 1
        elif d["opcode"] == codec.OP_FAX_DELTA and d["row_y"] < ROWS and d["row_y"] not in slot["rows"]:
            slot["rows"][d["row_y"]] = frame; self.useful += 1
        if slot["hello"] is not None and len(slot["rows"]) == ROWS:
            node = key[0]
            self.rx.ingest(slot["hello"], now_ms=now_ms, peer_id=node)
            for r in range(ROWS):
                self.rx.ingest(slot["rows"][r], now_ms=now_ms, peer_id=node)
            if self.rx.end_burst(node, now_ms=now_ms) == "snapshot":
                self.done[key] = bytes(self.rx.engine.state.fax[node])
                del self.pages[key]
                return self.done[key]
            del self.pages[key]
        return None


def simulate(image: bytes, anchors_bin: bytes, *, node_id=42, loss=0.3, seed=1, max_cycles=50):
    """Broadcast the carousel over a lossy channel until the receiver hydrates."""
    rng = random.Random(seed)
    ahash = codec.anchors_crc32(anchors_bin)
    ads = carousel(node_id, ahash, image, page=1)
    hy = Hydrator(anchors_bin)
    sent = 0
    for cycle in range(max_cycles):
        for a in ads:
            sent += 1
            if rng.random() < loss:
                continue
            got = hy.hear(a, now_ms=1000 + sent, sender_hint=node_id)
            if got is not None:
                return {"complete": True, "cycles": cycle + 1, "adverts_sent": sent,
                        "adverts_heard": hy.heard, "useful": hy.useful, "image_ok": got == bytes(image)}
    return {"complete": False, "cycles": max_cycles, "adverts_sent": sent}
