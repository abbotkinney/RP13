"""Canonical RP-13 v1 codec. Header = version[7:6] | opcode[5:0]."""
from __future__ import annotations
import struct, zlib
FRAME_SIZE=13
VERSION_V1=0
OP_HELLO=0x01
OP_KEYFRAME=0x10
OP_TABLE_PTR=0x11
OP_FAX_DELTA=0x12
OP_WEB_OPEN=0x20
OP_WEB_PATCH=0x21
OP_WEB_ACTION=0x22
OP_WEB_PATCH_EX=0x23
CAP_GPS=0x0001
CAP_TABLE=0x0002
CAP_FAX=0x0004
CAP_WEB=0x0008
CAP_RELAY=0x0010
KNOWN_OPS={OP_HELLO,OP_KEYFRAME,OP_TABLE_PTR,OP_FAX_DELTA,OP_WEB_OPEN,OP_WEB_PATCH,OP_WEB_ACTION,OP_WEB_PATCH_EX}
def make_header(opcode:int,version:int=0)->int:
    if not 0<=version<=3 or not 0<=opcode<=63: raise ValueError("version/opcode out of range")
    return (version<<6)|opcode
def parse_header(value:int)->tuple[int,int]: return (value>>6)&3,value&63
def encode(opcode:int,body:bytes,version:int=0)->bytes:
    if len(body)!=12: raise ValueError("body must be exactly 12 bytes")
    if version!=0: raise ValueError("v1 encoder only emits version 0")
    if opcode not in KNOWN_OPS: raise ValueError("unknown opcode")
    return bytes([make_header(opcode,version)])+body
def decode(frame:bytes,strict:bool=True):
    if len(frame)!=FRAME_SIZE:
        if strict: raise ValueError("frame length must be 13")
        return None
    ver,op=parse_header(frame[0])
    if ver!=0 or op not in KNOWN_OPS: return None
    b=frame[1:]
    d={"version":ver,"opcode":op,"body":b}
    if op==OP_HELLO:
        d.update(node_id=int.from_bytes(b[0:2],"big"),caps_mask=int.from_bytes(b[2:4],"big"),table_hash=int.from_bytes(b[4:8],"big"),uptime_s=int.from_bytes(b[8:12],"big"))
    elif op==OP_KEYFRAME:
        d.update(node_id=int.from_bytes(b[0:2],"big"),lat_e7=int.from_bytes(b[2:6],"big",signed=True),lon_e7=int.from_bytes(b[6:10],"big",signed=True),tick=int.from_bytes(b[10:12],"big"))
        if not -900000000<=d["lat_e7"]<=900000000 or not -1800000000<=d["lon_e7"]<=1800000000: return None
    elif op==OP_TABLE_PTR:
        d.update(anchor_idx=int.from_bytes(b[0:2],"big"),dx_i16=int.from_bytes(b[2:4],"big",signed=True),dy_i16=int.from_bytes(b[4:6],"big",signed=True),state_id=int.from_bytes(b[6:8],"big"),aux=b[8:12])
    elif op==OP_FAX_DELTA:
        d.update(row_y=int.from_bytes(b[0:2],"big"),xor_mask=b[2:12])
    elif op==OP_WEB_OPEN:
        try: slug=b[6:12].rstrip(bytes([0])).decode("ascii")
        except UnicodeDecodeError: return None
        d.update(page_id=b[0],tpl_id=b[1],node_id=int.from_bytes(b[2:4],"big"),theme=b[4],flags=b[5],slug_short=slug)
    elif op==OP_WEB_PATCH:
        d.update(page_id=b[0],slot_id=b[1],chunk_idx=b[2],utf8_bytes=b[3:12])
    elif op==OP_WEB_ACTION:
        d.update(page_id=b[0],btn_id=b[1],sender_id=int.from_bytes(b[2:4],"big"),arg_bytes=b[4:12])
    elif op==OP_WEB_PATCH_EX:
        d.update(node_id=int.from_bytes(b[0:2],"big"),page_id=b[2],slot_id=b[3],utf8_bytes=b[4:12])
    return d
def anchors_crc32(raw:bytes)->int: return zlib.crc32(raw)&0xffffffff
def pack_anchor(lat_e7:int,lon_e7:int)->bytes: return struct.pack(">ii",lat_e7,lon_e7)
def pack_table(anchors)->bytes: return b"".join(pack_anchor(int(a["lat_e7"]),int(a["lon_e7"])) for a in anchors)


# Canonical packet builders. All builders return exactly one 13-byte v1 frame.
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
    raw = value.encode("utf-8") if isinstance(value, str) else value
    if not isinstance(raw, bytes):
        raise TypeError("value must be str or bytes")
    # The field is a bounded UI slot fragment, not a general-purpose chat channel.
    return encode(OP_WEB_PATCH, bytes((page_id, slot_id, chunk_idx)) + _fixed_bytes(raw, 9))

def pack_web_action(page_id: int, btn_id: int, sender_id: int, arg: bytes = b"") -> bytes:
    return encode(OP_WEB_ACTION, bytes((page_id, btn_id)) + _u16(sender_id) + _fixed_bytes(arg, 8))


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
