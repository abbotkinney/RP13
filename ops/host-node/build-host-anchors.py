#!/usr/bin/env python3
"""Build only anchors.bin for the RP13 host runtime.

Unlike gen_anchors.py, this helper does not rewrite anchors.rs, anchors.py,
anchors.js, or anchors.json. Existing differing output is never overwritten.
"""
from __future__ import annotations

import argparse
import struct
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from gen_anchors import (  # noqa: E402
    MAX_LAT,
    MAX_LON,
    MIN_LAT,
    MIN_LON,
    STEP_METERS,
    build_anchor_grid,
)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--output",
        type=Path,
        default=ROOT / "anchors.bin",
        help="output path (default: repository-root anchors.bin)",
    )
    args = parser.parse_args()

    anchors, _dlat, _dlon, _cols, _rows = build_anchor_grid(
        MIN_LAT, MAX_LAT, MIN_LON, MAX_LON, STEP_METERS
    )
    payload = b"".join(
        struct.pack("!ii", int(item["lat_e7"]), int(item["lon_e7"]))
        for item in anchors
    )
    output = args.output.expanduser().resolve()
    if output.exists():
        existing = output.read_bytes()
        if existing == payload:
            print(f"Already current: {output} ({len(anchors)} anchors, {len(payload)} bytes)")
            return 0
        print(
            f"Refusing to overwrite existing file with different contents: {output}",
            file=sys.stderr,
        )
        print("Choose a new --output path or back up the existing file first.", file=sys.stderr)
        return 2

    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_bytes(payload)
    print(f"Created {output} ({len(anchors)} anchors, {len(payload)} bytes)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
