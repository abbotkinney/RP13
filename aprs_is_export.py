"""Export saved APRS-IS TNC2 lines as a portable LWeb JSON resource bundle.

No network client or RF transmitter is included. Input may be a saved APRS-IS
text capture or stdin; output is a self-contained JSON file or stdout.
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path
from typing import Iterable

from aprs_is_resource_adapter import APRSISResourceAdapter
from lweb_resource_engine import LWebResourceEngine


def export_aprs_lines(
    lines: Iterable[str],
    *,
    now_s: int,
    authority: str = "aprs.local",
) -> dict:
    if not isinstance(now_s, int) or isinstance(now_s, bool) or now_s < 0:
        raise ValueError("now_s must be a non-negative integer")
    resources = LWebResourceEngine(max_resource_bytes=4096)
    resources.register_namespace(authority, allow_unsigned=True)
    adapter = APRSISResourceAdapter(
        resources,
        namespace_authority=authority,
        publisher_id="aprs-is-file-import",
    )
    accepted = ignored = rejected = 0
    errors: list[str] = []

    for line_number, line in enumerate(lines, start=1):
        try:
            receipt = adapter.ingest_line(line, now_s=now_s)
        except (TypeError, ValueError) as exc:
            rejected += 1
            if len(errors) < 20:
                errors.append(f"line {line_number}: {exc}")
            continue
        if receipt is None:
            ignored += 1
        else:
            accepted += 1

    return build_resource_export(
        resources,
        now_s=now_s,
        accepted=accepted,
        ignored=ignored,
        rejected=rejected,
        errors=errors,
    )


def build_resource_export(
    resources: LWebResourceEngine,
    *,
    now_s: int,
    accepted: int = 0,
    ignored: int = 0,
    rejected: int = 0,
    errors: list[str] | None = None,
) -> dict:
    latest = []
    for versions in resources.manifests.values():
        manifest = max(versions, key=lambda item: item.revision)
        body = resources.objects[manifest.cid]
        latest.append({
            "manifest": {
                "canonical_name": manifest.canonical_name,
                "rid": manifest.rid,
                "revision": manifest.revision,
                "cid": manifest.cid,
                "size": manifest.size,
                "media_type": manifest.media_type,
                "issued_at": manifest.issued_at,
                "expires_at": manifest.expires_at,
                "publisher": manifest.publisher,
            },
            "document": json.loads(body.decode("ascii")),
        })
    latest.sort(key=lambda item: item["manifest"]["canonical_name"])
    return {
        "schema": "lweb.aprs.resource-export.v1",
        "exported_at": now_s,
        "source": "APRS-IS feed import",
        "trust": "unverified-aprs-is",
        "statistics": {
            "accepted_position_reports": accepted,
            "ignored_non_position_lines": ignored,
            "rejected_lines": rejected,
            "latest_station_resources": len(latest),
        },
        "errors": list(errors or [])[:20],
        "resources": latest,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", default="-", help="saved TNC2 text file, or - for stdin")
    parser.add_argument("--output", default="-", help="JSON output file, or - for stdout")
    parser.add_argument("--authority", default="aprs.local", help="LWeb namespace authority")
    parser.add_argument("--now", type=int, default=None, help="Unix receive/export time (default: current time)")
    args = parser.parse_args(argv)
    now_s = int(time.time()) if args.now is None else args.now

    if args.input == "-":
        lines = sys.stdin
        bundle = export_aprs_lines(lines, now_s=now_s, authority=args.authority)
    else:
        with Path(args.input).open("r", encoding="ascii", newline="") as source:
            bundle = export_aprs_lines(source, now_s=now_s, authority=args.authority)

    rendered = json.dumps(bundle, ensure_ascii=True, sort_keys=True, indent=2) + "\n"
    if args.output == "-":
        sys.stdout.write(rendered)
    else:
        Path(args.output).write_text(rendered, encoding="ascii")
    return 1 if bundle["statistics"]["rejected_lines"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
