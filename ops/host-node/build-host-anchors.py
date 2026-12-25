#!/usr/bin/env python3
"""Build only anchors.bin for the RP13 host runtime.

Unlike gen_anchors.py, this helper does not rewrite anchors.rs, anchors.py,
anchors.js, or anchors.json. Existing differing output is never overwritten.
"""
from __future__ import annotations

import argparse
import os
import struct
import sys
import tempfile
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
    requested_output = args.output.expanduser()
    output = requested_output.parent.resolve() / requested_output.name
    if output.is_symlink():
        print(f"Refusing to write through a symlink: {output}", file=sys.stderr)
        return 2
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
    fd, temporary_name = tempfile.mkstemp(
        prefix=f".{output.name}.", suffix=".tmp", dir=output.parent
    )
    temporary = Path(temporary_name)
    try:
        with os.fdopen(fd, "wb") as stream:
            stream.write(payload)
            stream.flush()
            os.fsync(stream.fileno())
        try:
            # Hard-link creation is atomic and fails rather than replacing a
            # file or symlink that appeared after the initial existence check.
            os.link(temporary, output)
        except FileExistsError:
            if output.is_symlink():
                print(f"Refusing to write through a symlink: {output}", file=sys.stderr)
                return 2
            if output.read_bytes() == payload:
                print(f"Already current: {output} ({len(anchors)} anchors, {len(payload)} bytes)")
                return 0
            print(
                f"Refusing to overwrite existing file with different contents: {output}",
                file=sys.stderr,
            )
            print("Choose a new --output path or back up the existing file first.", file=sys.stderr)
            return 2
    finally:
        temporary.unlink(missing_ok=True)

    print(f"Created {output} ({len(anchors)} anchors, {len(payload)} bytes)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
