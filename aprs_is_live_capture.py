"""Capture a filtered read-only APRS-IS feed into a portable LWeb JSON file."""
from __future__ import annotations

import argparse
import json
import os
import sys
import tempfile
import time
from pathlib import Path
from typing import Iterable

from aprs_is_client import APRSISReadOnlyClient
from aprs_is_export import build_resource_export
from aprs_is_resource_adapter import APRSISResourceAdapter
from lweb_resource_engine import LWebResourceEngine


def write_snapshot(
    resources: LWebResourceEngine,
    output_path: str | Path,
    *,
    now_s: int,
    accepted: int,
    ignored: int,
    rejected: int,
    errors: list[str],
) -> None:
    """Atomically replace the output file with the latest resource snapshot."""
    path = Path(output_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    bundle = build_resource_export(
        resources,
        now_s=now_s,
        accepted=accepted,
        ignored=ignored,
        rejected=rejected,
        errors=errors,
    )
    rendered = json.dumps(bundle, ensure_ascii=True, sort_keys=True, indent=2) + "\n"
    temp_name = None
    try:
        with tempfile.NamedTemporaryFile(
            "w", encoding="ascii", newline="\n", dir=path.parent,
            prefix=path.name + ".", suffix=".tmp", delete=False,
        ) as temp:
            temp_name = temp.name
            temp.write(rendered)
            temp.flush()
            os.fsync(temp.fileno())
        os.replace(temp_name, path)
    finally:
        if temp_name and os.path.exists(temp_name):
            os.unlink(temp_name)


def capture_lines(
    lines: Iterable[str | bytes],
    adapter: APRSISResourceAdapter,
    resources: LWebResourceEngine,
    output_path: str | Path,
    *,
    now_fn=time.time,
) -> dict:
    accepted = ignored = rejected = 0
    errors: list[str] = []
    for line_number, line in enumerate(lines, start=1):
        now_s = int(now_fn())
        try:
            receipt = adapter.ingest_line(line, now_s=now_s)
        except (TypeError, ValueError) as exc:
            rejected += 1
            if len(errors) < 20:
                errors.append(f"line {line_number}: {exc}")
            continue
        if receipt is None:
            ignored += 1
            continue
        accepted += 1
        write_snapshot(
            resources, output_path, now_s=now_s,
            accepted=accepted, ignored=ignored, rejected=rejected, errors=errors,
        )

    final_now = int(now_fn())
    write_snapshot(
        resources, output_path, now_s=final_now,
        accepted=accepted, ignored=ignored, rejected=rejected, errors=errors,
    )
    return {
        "accepted_position_reports": accepted,
        "ignored_non_position_lines": ignored,
        "rejected_lines": rejected,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--callsign", required=True, help="your assigned amateur callsign")
    parser.add_argument("--output", required=True, help="destination JSON file")
    parser.add_argument("--host", default="rotate.aprs2.net")
    parser.add_argument("--port", type=int, default=14580)
    parser.add_argument("--filter", default="r/34.06/-118.46/50",
                        help="APRS-IS range filter, default is West LA 50 km")
    parser.add_argument("--duration", type=int, default=300,
                        help="capture duration in seconds; 0 runs until feed closes")
    args = parser.parse_args(argv)
    if args.duration < 0 or args.duration > 86_400:
        parser.error("--duration must be 0..86400 seconds")

    resources = LWebResourceEngine(max_resource_bytes=4096)
    resources.register_namespace("aprs.local", allow_unsigned=True)
    adapter = APRSISResourceAdapter(
        resources, namespace_authority="aprs.local", publisher_id="aprs-is-live-capture"
    )
    counts = {"accepted_position_reports": 0, "ignored_non_position_lines": 0, "rejected_lines": 0}
    errors: list[str] = []
    start = time.monotonic()
    try:
        with APRSISReadOnlyClient(
            args.callsign, host=args.host, port=args.port, filter_spec=args.filter
        ) as feed:
            for line_number, line in enumerate(feed.iter_lines(), start=1):
                if args.duration and time.monotonic() - start >= args.duration:
                    break
                if line is None:
                    continue
                now_s = int(time.time())
                try:
                    receipt = adapter.ingest_line(line, now_s=now_s)
                except (TypeError, ValueError) as exc:
                    counts["rejected_lines"] += 1
                    if len(errors) < 20:
                        errors.append(f"line {line_number}: {exc}")
                    continue
                if receipt is None:
                    counts["ignored_non_position_lines"] += 1
                    continue
                counts["accepted_position_reports"] += 1
                write_snapshot(
                    resources, args.output, now_s=now_s,
                    accepted=counts["accepted_position_reports"],
                    ignored=counts["ignored_non_position_lines"],
                    rejected=counts["rejected_lines"], errors=errors,
                )
    except KeyboardInterrupt:
        pass
    except (OSError, ValueError) as exc:
        print(f"APRS-IS capture failed: {exc}", file=sys.stderr)
        return 2
    finally:
        write_snapshot(
            resources, args.output, now_s=int(time.time()),
            accepted=counts["accepted_position_reports"],
            ignored=counts["ignored_non_position_lines"],
            rejected=counts["rejected_lines"], errors=errors,
        )

    print(json.dumps(counts, sort_keys=True))
    return 1 if counts["rejected_lines"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
