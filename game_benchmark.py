"""Measure useful state-change throughput; no radio performance is simulated.

The built-in loopback mode is a software-only workload. Serial/UDP/audio-FSK/LoRa
must be measured by an external harness/adapter and reported independently.
"""
from __future__ import annotations

import argparse
import json
import time
from pathlib import Path

from game_state_engine import GameStateEngine


def run_loopback(manifest_path: Path, events: int) -> dict:
    engine = GameStateEngine.from_file(manifest_path)
    delivered = applied = 0
    started = time.perf_counter()
    names = ("PLAYER_RUNNING_NORTH", "PLAYER_RUNNING_SOUTH", "PLAYER_STOPPED")
    for index in range(events):
        delivered += 1
        result = engine.apply_bundle(names[index % len(names)], entity_id="player-1")
        if result.status == "APPLIED":
            applied += 1
        engine.step(1)
    elapsed = time.perf_counter() - started
    return {
        "transport": "software-loopback (not radio measurement)",
        "events_sent": events,
        "events_delivered_to_engine": delivered,
        "events_correctly_applied": applied,
        "elapsed_seconds": round(elapsed, 6),
        "delivered_events_per_second": round(delivered / elapsed, 2) if elapsed else 0,
        "applied_events_per_second": round(applied / elapsed, 2) if elapsed else 0,
        "rp13_frame_bytes": 13,
        "physical_bitrate_bps": None,
        "note": "No serial, UDP, audio FSK, or LoRa PHY was exercised."
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--manifest", type=Path, default=Path(__file__).with_name("game_profile_v1.json"))
    parser.add_argument("--events", type=int, default=10000)
    args = parser.parse_args()
    if args.events <= 0:
        parser.error("--events must be positive")
    print(json.dumps(run_loopback(args.manifest, args.events), indent=2))


if __name__ == "__main__":
    main()
