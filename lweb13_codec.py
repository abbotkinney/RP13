"""LWeb13 v1 reverse-pointer codec.

No text payloads. A frame resolves against a receiver-side symbol table.
Exactly 13 bytes, big-endian, plaintext.
"""
from dataclasses import dataclass
import struct

FRAME_LEN = 13
MODE_REVERSE_POINTER = 0x2


@dataclass(frozen=True)
class ReversePointer:
    node: int
    rev_ptr: int
    dx: int
    dy: int
    state_id: int
    aux: bytes = b"\x00" * 4


def encode_pointer(frame: ReversePointer) -> bytes:
    if not 0 <= frame.node <= 15:
        raise ValueError("node label must fit four bits")
    if not 0 <= frame.rev_ptr <= 65535 or not 0 <= frame.state_id <= 65535:
        raise ValueError("pointer and state_id must fit u16")
    if not -32768 <= frame.dx <= 32767 or not -32768 <= frame.dy <= 32767:
        raise ValueError("dx and dy must fit i16")
    if len(frame.aux) != 4:
        raise ValueError("aux must be exactly four bytes")
    return struct.pack("!B H h h H 4s",
                       (MODE_REVERSE_POINTER << 4) | frame.node,
                       frame.rev_ptr, frame.dx, frame.dy,
                       frame.state_id, frame.aux)


def decode_pointer(packet: bytes) -> ReversePointer:
    if len(packet) != FRAME_LEN:
        raise ValueError(f"expected exactly {FRAME_LEN} bytes")
    header, rev_ptr, dx, dy, state_id, aux = struct.unpack("!B H h h H 4s", packet)
    if header >> 4 != MODE_REVERSE_POINTER:
        raise ValueError("not an LWeb13 reverse-pointer frame")
    return ReversePointer(header & 0x0F, rev_ptr, dx, dy, state_id, aux)


def resolve_pointer(packet: bytes, symbols: dict[int, dict]) -> dict:
    frame = decode_pointer(packet)
    symbol = symbols.get(frame.rev_ptr)
    if symbol is None:
        raise ValueError(f"unknown reverse pointer {frame.rev_ptr}")
    allowed = symbol.get("states")
    if allowed is not None and frame.state_id not in allowed:
        raise ValueError(f"state {frame.state_id} is invalid for pointer {frame.rev_ptr}")
    return {
        "node": frame.node,
        "rev_ptr": frame.rev_ptr,
        "symbol": symbol,
        "dx": frame.dx,
        "dy": frame.dy,
        "state_id": frame.state_id,
        "aux": frame.aux,
    }
