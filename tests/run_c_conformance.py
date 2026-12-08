"""Feed the shared vectors.json frame corpus into the native C dispatch test."""
from __future__ import annotations
import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
VECTORS = ROOT / "vectors.json"

def main() -> int:
    binary = Path(sys.argv[1]) if len(sys.argv) > 1 else Path("/tmp/rp13-c-conformance")
    data = json.loads(VECTORS.read_text(encoding="utf-8"))
    lines = []
    for item in data["vectors"]:
        expected = "DROP_MALFORMED" if item["expected"].get("action") == "DROP" else "APPLIED"
        lines.append(f'{item["hex"]}|{expected}')
    # Exercise invalid length and null-input guards in the same executable's
    # dispatch API through its separate built-in smoke tests.
    proc = subprocess.run([str(binary)], input="\n".join(lines) + "\n",
                          text=True, capture_output=True, check=False)
    if proc.stdout:
        print(proc.stdout, end="")
    if proc.stderr:
        print(proc.stderr, end="", file=sys.stderr)
    return proc.returncode

if __name__ == "__main__":
    raise SystemExit(main())
