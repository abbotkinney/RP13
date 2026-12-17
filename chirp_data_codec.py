"""Chirp Data Frame v1 codec.

CDF is separate from RP13. It is a self-contained packet envelope and does not
require discovery, sessions, acknowledgements, or a known peer.
"""
from __future__ import annotations

import struct
from typing import NamedTuple

MAGIC = 0xC7
VERSION = 0x01
HEADER_SIZE = 13
MAX_PAYLOAD = 255
BROADCAST = 0xFFFF
ANONYMOUS = 0xFFFF
FLAG_RECEIPT_REQUESTED = 0x01
_ALLOWED_FLAGS = FLAG_RECEIPT_REQUESTED
_HEADER = struct.Struct("!BBBBHHHBBB")

KIND_RAW = 0x01
KIND_UTF8 = 0x02
KIND_TYPED = 0x03
KIND_SENSOR = 0x04
KIND_POINTER = 0x05
KIND_IMAGE = 0x06
KIND_AUDIO = 0x07
KIND_OBJECT = 0x08
KIND_HEARTBEAT = 0x09


class ChirpDataFrame(NamedTuple):
    kind: int
    flags: int
    source: int
    destination: int
    sequence: int
    fragment_index: int
    fragment_count: int
    payload: bytes

    @property
    def receipt_requested(self) -> bool:
        return bool(self.flags & FLAG_RECEIPT_REQUESTED)


def encode(frame: ChirpDataFrame) -> bytes:
    payload = bytes(frame.payload)
    if not 1 <= len(payload) <= MAX_PAYLOAD:
        raise ValueError("payload must contain 1..255 bytes")
    if not 1 <= frame.kind <= 0xFF:
        raise ValueError("kind must fit u8 and zero is reserved")
    if frame.flags & ~_ALLOWED_FLAGS:
        raise ValueError("reserved flag bits must be zero")
    for name, value in (("source", frame.source),
                        ("destination", frame.destination),
                        ("sequence", frame.sequence)):
        if not 0 <= value <= 0xFFFF:
            raise ValueError(f"{name} must fit u16")
    if not 1 <= frame.fragment_count <= 0xFF:
        raise ValueError("fragment_count must be 1..255")
    if not 0 <= frame.fragment_index < frame.fragment_count:
        raise ValueError("fragment_index must be less than fragment_count")
    if frame.fragment_count == 1 and frame.fragment_index != 0:
        raise ValueError("unfragmented frame must use fragment_index zero")

    header = _HEADER.pack(
        MAGIC, VERSION, frame.kind, frame.flags, frame.source,
        frame.destination, frame.sequence, frame.fragment_index,
        frame.fragment_count, len(payload),
    )
    return header + payload


def decode(packet: bytes) -> ChirpDataFrame:
    packet = bytes(packet)
    if len(packet) < HEADER_SIZE:
        raise ValueError("packet shorter than CDF header")
    (magic, version, kind, flags, source, destination, sequence,
     fragment_index, fragment_count, payload_length) = _HEADER.unpack(
        packet[:HEADER_SIZE]
    )
    if magic != MAGIC:
        raise ValueError("invalid CDF magic")
    if version != VERSION:
        raise ValueError("unsupported CDF version")
    if kind == 0:
        raise ValueError("payload kind zero is reserved")
    if flags & ~_ALLOWED_FLAGS:
        raise ValueError("reserved flag bits must be zero")
    if payload_length == 0:
        raise ValueError("empty payload is not valid in CDF v1")
    if len(packet) != HEADER_SIZE + payload_length:
        raise ValueError("packet length does not match payload_length")
    if fragment_count == 0 or fragment_index >= fragment_count:
        raise ValueError("invalid fragment range")
    if fragment_count == 1 and fragment_index != 0:
        raise ValueError("unfragmented frame must use fragment_index zero")
    return ChirpDataFrame(
        kind, flags, source, destination, sequence, fragment_index,
        fragment_count, packet[HEADER_SIZE:],
    )
