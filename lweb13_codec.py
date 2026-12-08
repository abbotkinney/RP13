"""Minimal LWeb13 v1 frame codec skeleton.

This is a web-overlay profile, not the RP13 spatial codec.
Frames are plaintext and exactly 13 bytes.
"""
from dataclasses import dataclass

FRAME_LEN = 13
MAX_OPCODE = 0x0F

BEACON = 0x0
WEB_OPEN = 0x1
WEB_PATCH = 0x2
WEB_ACTION = 0x3
FAX_DELTA = 0x4


@dataclass(frozen=True)
class Frame:
    opcode: int
    node_label: int
    ref_a: int
    ref_b: int
    payload: bytes


def encode(frame: Frame) -> bytes:
    if not 0 <= frame.opcode <= MAX_OPCODE:
        raise ValueError("opcode must fit in 4 bits")
    if not 0 <= frame.node_label <= 0x0F:
        raise ValueError("node_label must fit in 4 bits")
    if not 0 <= frame.ref_a <= 0xFF or not 0 <= frame.ref_b <= 0xFF:
        raise ValueError("references must fit in 8 bits")
    if len(frame.payload) != 10:
        raise ValueError("LWeb13 payload must be exactly 10 bytes")
    return bytes(((frame.opcode << 4) | frame.node_label,
                  frame.ref_a, frame.ref_b)) + frame.payload


def decode(raw: bytes) -> Frame:
    if len(raw) != FRAME_LEN:
        raise ValueError(f"expected {FRAME_LEN} bytes, got {len(raw)}")
    header = raw[0]
    return Frame(
        opcode=(header >> 4) & 0x0F,
        node_label=header & 0x0F,
        ref_a=raw[1],
        ref_b=raw[2],
        payload=raw[3:13],
    )


def make_patch(node_label: int, page_id: int, slot_id: int,
               chunk_index: int, data: bytes) -> bytes:
    """Create one patch chunk: 1-byte chunk index + up to 9 data bytes.

    NUL terminates a multi-chunk message. Embedded NUL is not supported.
    """
    if not 0 <= chunk_index <= 0xFF:
        raise ValueError("chunk_index must fit in one byte")
    if len(data) > 9 or b"\x00" in data:
        raise ValueError("patch data must be <=9 bytes and contain no NUL")
    payload = bytes((chunk_index,)) + data.ljust(9, b"\x00")
    return encode(Frame(WEB_PATCH, node_label, page_id, slot_id, payload))
