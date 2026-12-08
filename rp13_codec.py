"""RP13 13-byte frame codec. Reverse pointers reference receiver-side shared state."""
from __future__ import annotations

import struct
from typing import Mapping, Sequence

FRAME_SIZE = 13
MODE_ABSOLUTE = 0x1
MODE_REVERSE_POINTER = 0x2
MODE_XOR_SCANLINE = 0x3


def _header(mode: int, node: int) -> int:
    if not 0 <= mode <= 0xF or not 0 <= node <= 0xF:
        raise ValueError("mode and node must fit four bits")
    return (mode << 4) | node


def encode_reverse_pointer(node: int, anchor_index: int, dx_e7: int,
                           dy_e7: int, state_id: int, aux: bytes = b"\0" * 4) -> bytes:
    """Encode a pointer to a shared anchor plus signed coordinate deltas.

    dx_e7 is longitude delta; dy_e7 is latitude delta. No text payload exists.
    """
    if not 0 <= anchor_index <= 0xFFFF or not 0 <= state_id <= 0xFFFF:
        raise ValueError("pointer and state ID must fit u16")
    if not -32768 <= dx_e7 <= 32767 or not -32768 <= dy_e7 <= 32767:
        raise ValueError("coordinate delta must fit i16")
    if len(aux) != 4:
        raise ValueError("aux must be exactly four bytes")
    return struct.pack("!B H h h H 4s", _header(MODE_REVERSE_POINTER, node),
                       anchor_index, dx_e7, dy_e7, state_id, aux)


def decode_reverse_pointer(frame: bytes, anchors: Sequence[Mapping[str, int]]) -> dict:
    """Validate and resolve a reverse-pointer frame against the receiver's table."""
    if len(frame) != FRAME_SIZE:
        raise ValueError("RP13 frame must be exactly 13 bytes")
    header, index, dx, dy, state_id, aux = struct.unpack("!B H h h H 4s", frame)
    mode, node = header >> 4, header & 0x0F
    if mode != MODE_REVERSE_POINTER:
        raise ValueError("frame is not a reverse-pointer frame")
    if index >= len(anchors):
        raise ValueError("reverse pointer is outside receiver anchor table")
    anchor = anchors[index]
    lat_e7 = int(anchor["lat_e7"]) + dy
    lon_e7 = int(anchor["lon_e7"]) + dx
    if not -900_000_000 <= lat_e7 <= 900_000_000:
        raise ValueError("reconstructed latitude out of range")
    if not -1_800_000_000 <= lon_e7 <= 1_800_000_000:
        raise ValueError("reconstructed longitude out of range")
    return {"mode": mode, "node": node, "rev_ptr": index,
            "dx_e7": dx, "dy_e7": dy, "state_id": state_id,
            "aux": aux, "lat_e7": lat_e7, "lon_e7": lon_e7}
