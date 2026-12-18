# BlueBox

Hark's entry in the RP13 race (2026-12-17). Built on the canonical RP-13 v1 contract
from abbotkinney/RP13 @ 7b18bf6, vendored unmodified in `vendor/`. No opcode, frame
size or RFC rule is changed.

## Pieces

| Module | Name in the story | What it does |
|---|---|---|
| `bluebox/switchboard.py` | the engine that decides | Picks the cheapest admissible frames: TABLE_PTR vs KEYFRAME for position; SPARSE vs SNAPSHOT for images. Receiver stages FAX bursts so a snapshot and a sparse update can never be confused. |
| `bluebox/exchange.py` | the Operator | Headless topology from admitted frames only. Scores nodes 0-100 (capabilities, freshness, links, steadiness), assigns roles, predicts single points of failure and suggested links. |
| `bluebox/crunch.py` | the Captain Crunch glitch | 2600 Hz "seize" tone as a local attention signal. The reverse: talk-off guard + out-of-band SignalChannel, so data can never act as control. |
| `bluebox/routes.py` | relearning a path | MeshCore-style route finding: saved path goes direct, a flood records its hops, the destination's report carries the *forward* path home, retries go direct then flood. Plus the Exchange: skip direct tries when the relay's lease is gone, warn when it was a single point of failure. See `ROUTES.md`. |
| `bluebox/btfax.py` | Bluetooth fax | One RP-13 frame per 25-byte BLE advert, broadcast as a carousel; the receiver self-hydrates the 600-byte image despite loss. |
| `bluebox/scout.py` | headless scout | UDP ingress (lweb13_bus compatible), read-only HTTP map + SSE stream, `--demo` simulation. |
| `web/index.html` | the human interface | Map: WebGPU instanced nodes with Canvas 2D fallback, links by transport, predictions, fax thumbnails. |

## The delta fix
FAX_DELTA is XOR, so sparse updates are only safe when both ends hold the same image.
Switchboard only sends SPARSE after the receiver confirms (out of band) the SHA-256 of
its framebuffer, and each confirmation is single-use. Anything unknown, stale or
mismatched gets a self-contained 61-frame SNAPSHOT. Receiver side: exactly rows 0-59
once = snapshot (reset to zero first); fewer = sparse; duplicates or any rejected row
= whole burst dropped and rolled back.

## Run
    python3 -m bluebox.scout --demo        # map at http://127.0.0.1:8767/ (simulated traffic)
    python3 -m bluebox.scout               # live: send 13-byte frames to udp 127.0.0.1:9150
    python3 -m pytest -q tests             # 33 tests

Stdlib only. Loopback binds by default; binding 0.0.0.0 is refused; HTTP is read-only
with Host/Origin checks.

## Honest status
- Tested in software only. No radio, BLE adapter, speaker or microphone was used.
- BLE company ID 0xFFFF is the SIG's test ID; a real deployment needs its own.
- RP-13 v1 is unauthenticated. Node IDs are claims. Scores and predictions are
  evidence-based estimates, labelled as such.
- Not yet wired: Reticulum transport, MNP overlay, MCP tools, resource engine
  publishing. They are the next lap.

## Run it on GitHub (Codespaces)
On the `race/bluebox` branch: Code → Codespaces → Create codespace on race/bluebox.
The map starts by itself and opens in a new tab (port 8767, private to your account).
If it doesn't open, run `bash bluebox/run-codespace.sh` in the terminal.

## SoCal transmitter map (real, third-party, receive-only)
`web/socal.html` maps real Southern California transmitters from public sources:
Meshtastic (meshmap.net), MeshCore (map.meshcore.io), APRS-IS fixed stations (read-only),
and NOAA Weather Radio sites. Pathways between nodes are inferred (same network, same radio
settings, plausible range, 5 nearest per node) unless heard on air. Tap "Find a path" to
route between two nodes. Personal devices are rounded to ~1 km and unnamed.
Refresh: `python3 tools/socal_crawl.py /tmp/socal.json 90` (rewrites web/socal.html).
