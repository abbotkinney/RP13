"""UDP datagram adapter for Chirp Data Frame v1.

This is a simple packet transport/reference adapter, not a mesh router and
not a secure messaging channel. It preserves one datagram as one CDF packet.
"""
from __future__ import annotations

import socket
from typing import Any


class UDPTransport:
    def __init__(
        self,
        destination: tuple[str, int],
        *,
        max_packet_size: int = 268,
        sock: Any | None = None,
    ) -> None:
        if not 14 <= max_packet_size <= 65507:
            raise ValueError("max_packet_size must be 14..65507")
        host, port = destination
        if not host or not 1 <= int(port) <= 65535:
            raise ValueError("destination must be a host and UDP port")
        self.destination = (host, int(port))
        self._max_packet_size = max_packet_size
        self._socket = sock if sock is not None else socket.socket(
            socket.AF_INET, socket.SOCK_DGRAM
        )
        self._owns_socket = sock is None

    @property
    def max_packet_size(self) -> int:
        return self._max_packet_size

    def send_packet(self, packet: bytes) -> None:
        packet = bytes(packet)
        if not 1 <= len(packet) <= self.max_packet_size:
            raise ValueError("packet exceeds configured UDP adapter budget")
        sent = self._socket.sendto(packet, self.destination)
        if sent != len(packet):
            raise OSError("UDP socket did not accept the complete datagram")

    def close(self) -> None:
        if self._owns_socket:
            self._socket.close()

    def __enter__(self) -> "UDPTransport":
        return self

    def __exit__(self, *_: object) -> None:
        self.close()


class UDPReceiver:
    def __init__(
        self,
        bind: tuple[str, int] = ("127.0.0.1", 0),
        *,
        max_packet_size: int = 268,
        sock: Any | None = None,
    ) -> None:
        if not 14 <= max_packet_size <= 65507:
            raise ValueError("max_packet_size must be 14..65507")
        self.max_packet_size = max_packet_size
        self._socket = sock if sock is not None else socket.socket(
            socket.AF_INET, socket.SOCK_DGRAM
        )
        self._owns_socket = sock is None
        if self._owns_socket:
            self._socket.bind(bind)

    @property
    def address(self) -> tuple[str, int]:
        return self._socket.getsockname()

    def receive_packet(self, timeout: float | None = None) -> bytes:
        self._socket.settimeout(timeout)
        packet, _peer = self._socket.recvfrom(self.max_packet_size + 1)
        if len(packet) > self.max_packet_size:
            raise ValueError("received datagram exceeds configured packet budget")
        return packet

    def close(self) -> None:
        if self._owns_socket:
            self._socket.close()

    def __enter__(self) -> "UDPReceiver":
        return self

    def __exit__(self, *_: object) -> None:
        self.close()
