"""Length-prefixed byte-stream adapter for Chirp Data Frame packets.

USB CDC and UART are byte streams, not packet transports. This adapter uses a
2-byte big-endian length prefix to preserve one CDF packet per serial record.
No pyserial dependency is required; any binary file-like stream can be used.
"""
from __future__ import annotations

from typing import BinaryIO


def _read_exact(stream: BinaryIO, count: int) -> bytes:
    chunks = bytearray()
    while len(chunks) < count:
        part = stream.read(count - len(chunks))
        if not part:
            raise EOFError("serial stream ended inside a packet record")
        chunks.extend(part)
    return bytes(chunks)


def _write_all(stream: BinaryIO, data: bytes) -> None:
    offset = 0
    while offset < len(data):
        written = stream.write(data[offset:])
        if written is None:
            return
        if written <= 0:
            raise OSError("serial stream did not accept packet bytes")
        offset += written
    flush = getattr(stream, "flush", None)
    if flush is not None:
        flush()


class SerialPacketTransport:
    """PacketTransport-compatible wrapper around a binary serial stream."""

    def __init__(self, stream: BinaryIO, *, max_packet_size: int = 255) -> None:
        if not 1 <= max_packet_size <= 65535:
            raise ValueError("max_packet_size must be 1..65535")
        self.stream = stream
        self._max_packet_size = max_packet_size

    @property
    def max_packet_size(self) -> int:
        return self._max_packet_size

    def send_packet(self, packet: bytes) -> None:
        packet = bytes(packet)
        if not 1 <= len(packet) <= self.max_packet_size:
            raise ValueError("packet exceeds configured serial budget")
        record = len(packet).to_bytes(2, "big") + packet
        _write_all(self.stream, record)

    def receive_packet(self) -> bytes:
        length = int.from_bytes(_read_exact(self.stream, 2), "big")
        if not 1 <= length <= self.max_packet_size:
            raise ValueError("serial record length exceeds configured packet budget")
        return _read_exact(self.stream, length)
