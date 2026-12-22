"""Canonical RP-13 base codec plus the one-byte MNP bridge."""
from __future__ import annotations
import struct, zlib

# RP-13 remains the original 13 bytes. An MNP-carrying packet is those exact
# 13 bytes followed by one bridge byte (14 bytes total).
FRAME_SIZE = 13
MNP_FRAME_SIZE = 14
MNP_BRIDGE_OFFSET = 13
VERSION_V1 = 0
OP_HELLO = 0x01
OP_KEYFRAME = 0x10
OP_TABLE_PTR = 0x11
OP_FAX_DELTA = 0x12
OP_WEB_OPEN = 0x20
OP_WEB_PATCH = 0x21
OP_WEB_ACTION = 0x22
OP_WEB_PATCH_EX = 0x23
CAP_GPS = 0x0001
CAP_TABLE = 0x0002
CAP_FAX = 0x0004
CAP_WEB = 0x0008
CAP_RELAY = 0x0010
KNOWN_OPS = {OP_HELLO, OP_KEYFRAME, OP_TABLE_PTR, OP_FAX_DELTA,
             OP_WEB_OPEN, OP_WEB_PATCH, OP_WEB_ACTION, OP_WEB_PATCH_EX}

# MNP bridge byte: [7:4] verb, [3] polarity, [2:0] context.
MNP_LOCAL = 0x0
MNP_PRESENCE = 0x1
MNP_CAPABILITY = 0x2
MNP_INTENT = 0x3
MNP_NEGOTIATE = 0x4
MNP_EXECUTE = 0x5
MNP_NAT_PUNCH = 0xD
MNP_WG_ROTATE = 0xE

def pack_mnp_bridge(verb: int = MNP_LOCAL, polarity: int = 0, context: int = 0) -> int:
    if not 0 <= verb <= 0x0F:
        raise ValueError("MNP verb out of range")
    if polarity not in (0, 1):
        raise ValueError("polarity must be 0 or 1")
    if not 0 <= context <= 7:
        raise ValueError("MNP context out of range")
    return (verb << 4) | (polarity << 3) | context

def unpack_mnp_bridge(value: int) -> dict:
    if not isinstance(value, int) or not 0 <= value <= 0xFF:
        raise ValueError("MNP bridge must be one byte")
    return {
        "mnp_bridge": value,
        "mnp_verb": (value >> 4) & 0x0F,
        "mnp_polarity": (value >> 3) & 0x01,
        "mnp_context": value & 0x07,
    }

def append_mnp_bridge(frame: bytes, verb: int = MNP_LOCAL,
                      polarity: int = 0, context: int = 0) -> bytes:
    """Append one MNP byte without changing any of the original 13 RP-13 bytes."""
    if not isinstance(frame, (bytes, bytearray, memoryview)) or len(frame) != FRAME_SIZE:
        raise ValueError("RP-13 base frame must be exactly 13 bytes")
    base = bytes(frame)
    if decode(base, strict=False) is None:
        raise ValueError("invalid RP-13 base frame")
    return base + bytes((pack_mnp_bridge(verb, polarity, context),))

def decode_mnp(frame: bytes, strict: bool = True):
    """Decode a 14-byte RP-13+MNP packet; base bytes are decoded unchanged."""
    if not isinstance(frame, (bytes, bytearray, memoryview)):
        if strict:
            raise TypeError("frame must be bytes-like")
        return None
    raw = bytes(frame)
    if len(raw) != MNP_FRAME_SIZE:
        if strict:
            raise ValueError("RP-13+MNP packet must be exactly 14 bytes")
        return None
    base = decode(raw[:FRAME_SIZE], strict=False)
    if base is None:
        return None
    result = dict(base)
    result.update(unpack_mnp_bridge(raw[MNP_BRIDGE_OFFSET]))
    result["base_frame"] = raw[:FRAME_SIZE]
    result["frame"] = raw
    return result

def make_header(opcode: int, version: int = 0) -> int:
    if not 0 <= version <= 3 or not 0 <= opcode <= 63:
        raise ValueError("version/opcode out of range")
    return (version << 6) | opcode

def parse_header(value: int) -> tuple[int, int]:
    return (value >> 6) & 3, value & 63

def encode(opcode: int, body: bytes, version: int = 0) -> bytes:
    if len(body) != 12:
        raise ValueError("body must be exactly 12 bytes")
    if version != 0:
        raise ValueError("v1 encoder only emits version 0")
    if opcode not in KNOWN_OPS:
        raise ValueError("unknown opcode")
    return bytes([make_header(opcode, version)]) + body

def decode(frame: bytes, strict: bool = True):
    if len(frame) != FRAME_SIZE:
        if strict:
            raise ValueError("base RP-13 frame must be exactly 13 bytes")
        return None
    ver, op = parse_header(frame[0])
    if ver != 0 or op not in KNOWN_OPS:
        return None
    b = frame[1:]
    d = {"version": ver, "opcode": op, "body": b}
    if op == OP_HELLO:
        d.update(node_id=int.from_bytes(b[0:2], "big"), caps_mask=int.from_bytes(b[2:4], "big"), table_hash=int.from_bytes(b[4:8], "big"), uptime_s=int.from_bytes(b[8:12], "big"))
    elif op == OP_KEYFRAME:
        d.update(node_id=int.from_bytes(b[0:2], "big"), lat_e7=int.from_bytes(b[2:6], "big", signed=True), lon_e7=int.from_bytes(b[6:10], "big", signed=True), tick=int.from_bytes(b[10:12], "big"))
        if not -900000000 <= d["lat_e7"] <= 900000000 or not -1800000000 <= d["lon_e7"] <= 1800000000:
            return None
    elif op == OP_TABLE_PTR:
        d.update(anchor_idx=int.from_bytes(b[0:2], "big"), dx_i16=int.from_bytes(b[2:4], "big", signed=True), dy_i16=int.from_bytes(b[4:6], "big", signed=True), state_id=int.from_bytes(b[6:8], "big"), aux=b[8:12])
    elif op == OP_FAX_DELTA:
        d.update(row_y=int.from_bytes(b[0:2], "big"), xor_mask=b[2:12])
    elif op == OP_WEB_OPEN:
        try:
            slug = b[6:12].rstrip(bytes([0])).decode("ascii")
        except UnicodeDecodeError:
            return None
        d.update(page_id=b[0], tpl_id=b[1], node_id=int.from_bytes(b[2:4], "big"), theme=b[4], flags=b[5], slug_short=slug)
    elif op == OP_WEB_PATCH:
        d.update(page_id=b[0], slot_id=b[1], chunk_idx=b[2], utf8_bytes=b[3:12])
        try:
            d["utf8_text"] = b[3:12].split(bytes([0]), 1)[0].decode("utf-8")
        except UnicodeDecodeError:
            # WEB_PATCH is chunked; a UTF-8 code point may cross a chunk boundary.
            # Preserve the exact bytes and leave text decoding to the reassembler.
            d["utf8_text"] = None
    elif op == OP_WEB_ACTION:
        d.update(page_id=b[0], btn_id=b[1], sender_id=int.from_bytes(b[2:4], "big"), arg_bytes=b[4:12])
        try:
            d["arg_ascii"] = b[4:12].rstrip(bytes([0])).decode("ascii")
        except UnicodeDecodeError:
            d["arg_ascii"] = None
    elif op == OP_WEB_PATCH_EX:
        d.update(node_id=int.from_bytes(b[0:2], "big"), page_id=b[2], slot_id=b[3], utf8_bytes=b[4:12])
        try:
            d["utf8_text"] = b[4:12].split(bytes([0]), 1)[0].decode("utf-8")
        except UnicodeDecodeError:
            # This field can also contain local dictionary/atom payloads.
            # Keep the raw bytes authoritative; text is only a convenience view.
            d["utf8_text"] = None
    return d

def anchors_crc32(raw: bytes) -> int:
    return zlib.crc32(raw) & 0xffffffff

def pack_anchor(lat_e7: int, lon_e7: int) -> bytes:
    return struct.pack(">ii", lat_e7, lon_e7)

def pack_table(anchors) -> bytes:
    return b"".join(pack_anchor(int(a["lat_e7"]), int(a["lon_e7"])) for a in anchors)

def _u16(value: int) -> bytes:
    if not 0 <= value <= 0xFFFF:
        raise ValueError("u16 out of range")
    return value.to_bytes(2, "big")

def _i16(value: int) -> bytes:
    if not -0x8000 <= value <= 0x7FFF:
        raise ValueError("i16 out of range")
    return value.to_bytes(2, "big", signed=True)

def _u32(value: int) -> bytes:
    if not 0 <= value <= 0xFFFFFFFF:
        raise ValueError("u32 out of range")
    return value.to_bytes(4, "big")

def _fixed_bytes(value: bytes, size: int) -> bytes:
    if not isinstance(value, bytes):
        raise TypeError("value must be bytes")
    return value[:size].ljust(size, b"\x00")

def pack_hello(node_id: int, caps_mask: int, table_hash: int, uptime_s: int) -> bytes:
    if node_id in (0, 0xFFFF):
        raise ValueError("node_id 0 and 65535 are reserved")
    return encode(OP_HELLO, _u16(node_id) + _u16(caps_mask) + _u32(table_hash) + _u32(uptime_s))

def pack_keyframe(node_id: int, lat_e7: int, lon_e7: int, tick: int) -> bytes:
    if node_id in (0, 0xFFFF):
        raise ValueError("node_id 0 and 65535 are reserved")
    if not -900000000 <= lat_e7 <= 900000000 or not -1800000000 <= lon_e7 <= 1800000000:
        raise ValueError("coordinates outside WGS84 range")
    body = _u16(node_id) + int(lat_e7).to_bytes(4, "big", signed=True) + int(lon_e7).to_bytes(4, "big", signed=True) + _u16(tick)
    return encode(OP_KEYFRAME, body)

def pack_table_ptr(anchor_idx: int, dx: int, dy: int, state_id: int, aux: bytes = b"") -> bytes:
    return encode(OP_TABLE_PTR, _u16(anchor_idx) + _i16(dx) + _i16(dy) + _u16(state_id) + _fixed_bytes(aux, 4))

def pack_fax_delta(row_y: int, xor_mask: bytes) -> bytes:
    return encode(OP_FAX_DELTA, _u16(row_y) + _fixed_bytes(xor_mask, 10))

def pack_web_open(page_id: int, tpl_id: int, node_id: int, theme: int, flags: int, slug: str) -> bytes:
    if not slug.isascii():
        raise ValueError("slug_short must be ASCII")
    body = bytes((page_id, tpl_id)) + _u16(node_id) + bytes((theme, flags)) + slug.encode("ascii")[:6].ljust(6, b"\x00")
    return encode(OP_WEB_OPEN, body)

def pack_web_patch(page_id: int, slot_id: int, chunk_idx: int, value: bytes | str) -> bytes:
    raw = _utf8_prefix(value, 9) if isinstance(value, str) else value
    if not isinstance(raw, bytes):
        raise TypeError("value must be str or bytes")
    return encode(OP_WEB_PATCH, bytes((page_id, slot_id, chunk_idx)) + _fixed_bytes(raw, 9))

def pack_web_action(page_id: int, btn_id: int, sender_id: int,
                    arg: bytes | str = b"") -> bytes:
    if isinstance(arg, str):
        try:
            raw = arg.encode("ascii")
        except UnicodeEncodeError as exc:
            raise ValueError("WEB_ACTION string arguments must be ASCII") from exc
    else:
        raw = arg
    return encode(OP_WEB_ACTION, bytes((page_id, btn_id)) + _u16(sender_id) + _fixed_bytes(raw, 8))

def _utf8_prefix(value: str, limit: int) -> bytes:
    """Return a valid UTF-8 prefix no longer than limit bytes."""
    raw = value.encode("utf-8")
    prefix = raw[:limit]
    while prefix:
        try:
            prefix.decode("utf-8")
            return prefix
        except UnicodeDecodeError as exc:
            prefix = prefix[:exc.start]
    return b""

def pack_web_patch_ex(node_id: int, page_id: int, slot_id: int, text: str) -> bytes:
    """Build host-attributed WEB_PATCH_EX; payload value is at most 8 UTF-8 bytes."""
    if not 1 <= node_id <= 0xFFFE:
        raise ValueError("node_id must be in 1..65534")
    if not 1 <= page_id <= 0xFF or not 1 <= slot_id <= 0xFF:
        raise ValueError("page_id and slot_id must be in 1..255")
    if not isinstance(text, str):
        raise TypeError("text must be str")
    value = _utf8_prefix(text, 8).ljust(8, b"\x00")
    return encode(OP_WEB_PATCH_EX, _u16(node_id) + bytes((page_id, slot_id)) + value)

def resolve_legacy_patch_host(page_id: int, active_node_ids) -> int | None:
    """Return the sole matching host; None means absent or ambiguous."""
    matches = sorted({int(node_id) for node_id in active_node_ids})
    return matches[0] if len(matches) == 1 else None
