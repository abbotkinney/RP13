"""Forward CRC-checked RP13 audio-FSK WAV bursts into the local LWeb UDP bus.

Default routing matches lweb13_bus.py: bind the configured RF/serial ingress
source port 9151 and send each decoded 13-byte frame to UDP port 9150.
"""
from __future__ import annotations

import argparse
import socket
from pathlib import Path

import rp13_codec
from audio_fsk_transport import read_wav


def forward_frame(
    frame: bytes,
    *,
    destination_host: str = "127.0.0.1",
    destination_port: int = 9150,
    source_host: str = "127.0.0.1",
    source_port: int = 9151,
) -> int:
    if rp13_codec.decode(frame, strict=False) is None:
        raise ValueError("decoded audio payload is not a valid 13-byte RP13 v1 frame")
    if not 0 <= destination_port <= 65535 or not 0 <= source_port <= 65535:
        raise ValueError("UDP ports must be in 0..65535")
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
        sock.bind((source_host, source_port))
        return sock.sendto(frame, (destination_host, destination_port))


def forward_wav(path: str | Path, **kwargs) -> int:
    """Decode and forward exactly one CRC-validated RP13 frame from a WAV."""
    return forward_frame(read_wav(path), **kwargs)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("wav", nargs="+", help="mono 16-bit 48 kHz audio-FSK WAV burst(s)")
    parser.add_argument("--destination-host", default="127.0.0.1")
    parser.add_argument("--destination-port", type=int, default=9150)
    parser.add_argument("--source-host", default="127.0.0.1")
    parser.add_argument("--source-port", type=int, default=9151)
    args = parser.parse_args()
    for path in args.wav:
        sent = forward_wav(
            path,
            destination_host=args.destination_host,
            destination_port=args.destination_port,
            source_host=args.source_host,
            source_port=args.source_port,
        )
        print(f"{Path(path)}: forwarded {sent} bytes to {args.destination_host}:{args.destination_port}")


if __name__ == "__main__":
    main()
