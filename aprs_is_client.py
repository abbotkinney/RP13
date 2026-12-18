"""Read-only APRS-IS TCP feed client.

The client sends exactly one login line using passcode -1, which is the
APRS-IS documented unverified/read-only login pattern. It exposes no packet
send method. Feed lines are bounded and passed to the TNC2 resource adapter.
"""
from __future__ import annotations

import re
import socket
from typing import Any, Callable, Iterator


_CALLSIGN = re.compile(r"[A-Z0-9]{1,6}(?:-[0-9]{1,2})?\Z")


def _validate_filter(value: str) -> str:
    parts = value.split("/")
    if len(parts) != 4 or parts[0] != "r":
        raise ValueError("filter must be an APRS-IS range filter r/lat/lon/km")
    try:
        lat, lon, distance = map(float, parts[1:])
    except ValueError as exc:
        raise ValueError("range filter values must be numeric") from exc
    if not (-90 <= lat <= 90 and -180 <= lon <= 180 and 1 <= distance <= 500):
        raise ValueError("range filter coordinates or distance are out of range")
    return f"r/{lat:g}/{lon:g}/{distance:g}"


class APRSISReadOnlyClient:
    """One APRS-IS receive connection; sends login only, never APRS packets."""

    def __init__(
        self,
        callsign: str,
        *,
        host: str = "rotate.aprs2.net",
        port: int = 14580,
        filter_spec: str = "r/34.06/-118.46/50",
        timeout: float = 15.0,
        connector: Callable[..., Any] = socket.create_connection,
    ) -> None:
        call = callsign.upper() if isinstance(callsign, str) else ""
        if not _CALLSIGN.fullmatch(call):
            raise ValueError("a valid amateur callsign is required")
        if not isinstance(host, str) or not host or any(ch.isspace() for ch in host):
            raise ValueError("host must be a non-empty hostname")
        if not isinstance(port, int) or isinstance(port, bool) or not 1 <= port <= 65535:
            raise ValueError("port must be in 1..65535")
        if not isinstance(timeout, (int, float)) or timeout <= 0:
            raise ValueError("timeout must be positive")
        self.callsign = call
        self.host = host
        self.port = port
        self.filter_spec = _validate_filter(filter_spec)
        self.timeout = float(timeout)
        self._connector = connector
        self._socket: Any | None = None
        self._reader: Any | None = None

    @property
    def login_line(self) -> bytes:
        return (
            f"user {self.callsign} pass -1 vers LWeb-RP13 1.0 "
            f"filter {self.filter_spec}\r\n"
        ).encode("ascii")

    def connect(self) -> "APRSISReadOnlyClient":
        if self._socket is not None:
            raise RuntimeError("client is already connected")
        sock = self._connector((self.host, self.port), self.timeout)
        try:
            sock.sendall(self.login_line)
            sock.settimeout(1.0)
            self._socket = sock
        except Exception:
            sock.close()
            raise
        return self

    def iter_lines(self) -> Iterator[bytes | None]:
        """Yield CR/LF lines; yield None every second when the feed is idle."""
        if self._socket is None:
            raise RuntimeError("connect() must be called before reading")
        buffer = bytearray()
        while True:
            try:
                chunk = self._socket.recv(1024)
            except socket.timeout:
                yield None
                continue
            if not chunk:
                if buffer:
                    raise ValueError("APRS-IS connection ended mid-line")
                return
            buffer.extend(chunk)
            while True:
                boundary = buffer.find(b"\r\n")
                if boundary < 0:
                    if len(buffer) > 512:
                        raise ValueError("APRS-IS line exceeds 512 bytes including CR/LF")
                    break
                line_end = boundary + 2
                if line_end > 512:
                    raise ValueError("APRS-IS line exceeds 512 bytes including CR/LF")
                line = bytes(buffer[:line_end])
                del buffer[:line_end]
                yield line

    def close(self) -> None:
        sock = self._socket
        self._socket = None
        if sock is not None:
            sock.close()

    def __enter__(self) -> "APRSISReadOnlyClient":
        return self.connect()

    def __exit__(self, *_: object) -> None:
        self.close()
