#!/usr/bin/env python3
"""Publish the local read-only RP13 topology feed to the LWeb WSS relay.

The local RP13 host remains authoritative. This connector only copies validated
host-generated schema-v1 snapshots; it cannot send frames or commands upstream.
"""
import argparse
import asyncio
import json
import os
import random
import sys

import websockets


async def heartbeat(relay):
    while True:
        await asyncio.sleep(60)
        await relay.send(json.dumps({"type": "heartbeat"}))


async def publish(local_url, relay_url, token):
    delay = 1
    while True:
        try:
            async with websockets.connect(
                local_url, max_size=2 * 1024 * 1024,
                ping_interval=20, ping_timeout=20,
            ) as local:
                async with websockets.connect(
                    relay_url, max_size=2 * 1024 * 1024,
                    ping_interval=20, ping_timeout=20,
                ) as relay:
                    await relay.send(json.dumps({"type": "auth", "token": token}))
                    ready = json.loads(await asyncio.wait_for(relay.recv(), timeout=10))
                    if ready.get("type") != "ready":
                        raise RuntimeError("relay did not authorize host publisher")
                    print("LWeb topology publisher connected; read-only snapshot forwarding active", flush=True)
                    delay = 1
                    heartbeat_task = asyncio.create_task(heartbeat(relay))
                    try:
                        async for raw in local:
                            snapshot = json.loads(raw)
                            if (
                                not isinstance(snapshot, dict)
                                or snapshot.get("schema_version") != 1
                                or not isinstance(snapshot.get("revision"), int)
                                or not isinstance(snapshot.get("nodes"), list)
                                or not isinstance(snapshot.get("links"), list)
                                or not isinstance(snapshot.get("observations"), list)
                            ):
                                print("Skipped invalid local topology snapshot", file=sys.stderr, flush=True)
                                continue
                            await relay.send(json.dumps(snapshot, separators=(",", ":"), sort_keys=True))
                    finally:
                        heartbeat_task.cancel()
                        try:
                            await heartbeat_task
                        except asyncio.CancelledError:
                            pass
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            print(f"Topology publisher disconnected: {exc}; retrying", file=sys.stderr, flush=True)
            await asyncio.sleep(delay + random.random() * min(1, delay / 4))
            delay = min(delay * 2, 30)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--local-url", default="ws://127.0.0.1:8766")
    parser.add_argument("--relay-url", default="wss://lweb-topology-relay.onrender.com/host")
    args = parser.parse_args()
    token = os.environ.get("LWEB_TOPOLOGY_RELAY_TOKEN")
    if not token or len(token) < 32:
        parser.error("set LWEB_TOPOLOGY_RELAY_TOKEN to the host token configured in the relay")
    try:
        asyncio.run(publish(args.local_url, args.relay_url, token))
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
