#!/usr/bin/env python3
"""Check the pinned Hark Codex registry contract without editing it."""
import json
import sys
from pathlib import Path


def main() -> int:
    if len(sys.argv) != 2:
        raise SystemExit("usage: check_codex_registry.py /path/to/hark-lweb")
    root = Path(sys.argv[1])
    table = json.loads((root / "codex" / "codex.json").read_text(encoding="utf-8"))
    profiles = table.get("profiles")
    if not isinstance(profiles, list):
        raise SystemExit("Codex profile list missing")
    profile_4d = [item for item in profiles if item.get("byte") == 0x4D]
    if len(profile_4d) != 1 or profile_4d[0].get("id") != "mnp/1":
        raise SystemExit("Codex 0x4D must be assigned exclusively to mnp/1")
    if any("hello_echo" in str(item.get("id", "")).lower() for item in profiles):
        raise SystemExit("HELLO_ECHO must not be assigned a Codex profile")
    spec = (root / "codex" / "CODEX.md").read_text(encoding="utf-8")
    if "0x4D is assigned exclusively to `mnp/1`" not in spec:
        raise SystemExit("Codex spec must state exclusive MNP/1 ownership of 0x4D")
    if "No signed `HELLO_ECHO` opcode/profile is assigned" not in spec:
        raise SystemExit("Codex spec must keep HELLO_ECHO unassigned")
    reread = (root / "reread" / "README.md").read_text(encoding="utf-8")
    if "HELLO_ECHO" not in reread or "Held for the RFC" not in reread:
        raise SystemExit("HELLO_ECHO must remain held for RFC-owner review")
    print("Codex registry OK: 0x4D=mnp/1; HELLO_ECHO unassigned.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
