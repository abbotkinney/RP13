"""Shared helpers for the L-Web node units (identity, selftest, hydrate, health).

Runs identically inside the NixOS microVM guest and directly on a host
(fallback path). Everything is configured through environment variables so the
same files are used in both places:

  RP13_DIR          read-only RP13 checkout (pinned commit)
  RP13_COMMIT       the commit the checkout was pinned to (informational)
  LWEB_STATE        persistent state dir (guest: /var/lib/lweb)
  LWEB_RUN          volatile status dir (guest: /run/lweb)
  LWEB_HYDRATE_PUB  Ed25519 public key (PEM) baked in at build time
  LWEB_MANIFEST_SOURCES  ':'-separated list of files to look for a manifest in
"""
from __future__ import annotations

import hashlib
import json
import os
import pathlib
import sys
import time

RP13_DIR = os.environ.get("RP13_DIR", "/etc/lweb/rp13")
RP13_COMMIT = os.environ.get("RP13_COMMIT", "unknown")
STATE = pathlib.Path(os.environ.get("LWEB_STATE", "/var/lib/lweb"))
RUN = pathlib.Path(os.environ.get("LWEB_RUN", "/run/lweb"))


def console(line: str) -> None:
    """Print one tagged line to stdout (journal+console in the guest) and,
    when writable, straight to /dev/console so it lands on the serial log even
    if journald forwarding is slow."""
    msg = f"[lweb] {line}"
    print(msg, flush=True)
    if os.environ.get("LWEB_DEVCONSOLE", "0") == "1":
        try:
            with open("/dev/console", "w") as c:
                c.write(msg + "\n")
        except OSError:
            pass


def write_status(name: str, data: dict) -> None:
    RUN.mkdir(parents=True, exist_ok=True)
    tmp = RUN / f".{name}.tmp"
    tmp.write_text(json.dumps(data, sort_keys=True))
    tmp.replace(RUN / f"{name}.json")


def read_status(name: str) -> dict | None:
    try:
        return json.loads((RUN / f"{name}.json").read_text())
    except (OSError, ValueError):
        return None


def mount_fstype(path: pathlib.Path) -> str:
    """Filesystem type of the mount that holds `path` (longest prefix match)."""
    best, fstype = "", "unknown"
    p = str(path.resolve()) if path.exists() else str(path)
    try:
        for line in open("/proc/mounts"):
            parts = line.split()
            mnt, typ = parts[1], parts[2]
            if (p == mnt or p.startswith(mnt.rstrip("/") + "/")) and len(mnt) > len(best):
                best, fstype = mnt, typ
    except OSError:
        pass
    return f"{fstype} at {best or '?'}"


def fingerprint(raw_pub: bytes) -> str:
    h = hashlib.sha256(raw_pub).hexdigest()
    return "SHA256:" + h


def rp13_on_path() -> None:
    for p in (RP13_DIR, os.path.join(RP13_DIR, "codex")):
        if p not in sys.path:
            sys.path.insert(0, p)


def now_ms() -> int:
    return int(time.monotonic() * 1000)
