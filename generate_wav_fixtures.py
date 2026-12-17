"""Generate dependency-free audio-FSK WAV fixtures for an RP13 FAX peer."""
from __future__ import annotations

import argparse
from pathlib import Path

import rp13_codec as codec
from audio_fsk_transport import write_wav


def generate_fixtures(
    anchors_path: str | Path,
    output_dir: str | Path,
    *,
    node_id: int = 7,
    uptime_s: int = 1,
) -> list[Path]:
    anchors = Path(anchors_path).read_bytes()
    if not anchors or len(anchors) % 8:
        raise ValueError("anchors file must contain complete 8-byte records")
    if not 1 <= node_id <= 0xFFFE:
        raise ValueError("node ID must be in 1..65534")
    destination = Path(output_dir)
    destination.mkdir(parents=True, exist_ok=True)
    table_hash = codec.anchors_crc32(anchors)
    frames = [
        ("01-hello-fax-capable.wav",
         codec.pack_hello(node_id, codec.CAP_TABLE | codec.CAP_FAX,
                          table_hash, uptime_s)),
        ("02-fax-row-00.wav",
         codec.pack_fax_delta(0, bytes([0xAA]) * 10)),
        ("03-fax-row-59.wav",
         codec.pack_fax_delta(59, bytes([0x55]) * 10)),
    ]
    paths = []
    for filename, frame in frames:
        path = destination / filename
        write_wav(path, frame)
        paths.append(path)
    return paths


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--anchors", default="anchors.bin")
    parser.add_argument("--output-dir", default="audio-fixtures")
    parser.add_argument("--node-id", type=int, default=7)
    parser.add_argument("--uptime", type=int, default=1)
    args = parser.parse_args()
    for path in generate_fixtures(
        args.anchors, args.output_dir, node_id=args.node_id, uptime_s=args.uptime
    ):
        print(path)


if __name__ == "__main__":
    main()
