"""RPJ L2 WebSocket gateway.

Browser clients subscribe with {"op":"subscribe","token":"..."} and publish
signed RPJ envelopes on the same connection. The RP-13 frame remains canonical.
"""
from __future__ import annotations

import argparse
import asyncio
import hmac
import json
import os
import time
from pathlib import Path

import websockets

import rp13_rpj
from rp13_state_engine import StateEngine


class StreamGateway:
    def __init__(self, anchors: bytes, keys: dict[int, bytes], read_token: str):
        if not read_token:
            raise ValueError("RPJ_STREAM_READ_TOKEN must be configured")
        self.engine = StateEngine(anchors)
        self.keys = keys
        self.read_token = read_token
        self.cache = rp13_rpj.IdempotencyCache()
        self.clients: set = set()

    def authorize_subscriber(self, token: object) -> bool:
        return isinstance(token, str) and hmac.compare_digest(token, self.read_token)

    def process(self, payload: object) -> dict:
        """Validate and apply one envelope; caller serializes access."""
        env = rp13_rpj.validate_envelope(payload, keyring=self.keys, require_signature=True)
        if self.cache.seen_or_add(env.envelope_id):
            return {
                "type": "rpj.duplicate", "rpj": 1, "id": env.envelope_id,
                "results": [{"r": "DUPLICATE"}],
            }
        results = rp13_rpj.apply_envelope(env, self.engine)
        failed = [item for item in results if item["r"] != "APPLIED"]
        status = "accepted" if not failed else ("partial" if len(failed) < len(results) else "rejected")
        event = {
            "type": "rpj.frames", "rpj": 1, "id": env.envelope_id,
            "status": status, "results": results,
            "frames": [frame.hex() for frame in env.frames],
            "ts": env.timestamp,
        }
        if env.correlation_id is not None:
            event["c"] = env.correlation_id
        return event


def load_keys() -> dict[int, bytes]:
    try:
        values = json.loads(os.environ.get("RPJ_KEYS_JSON", "{}"))
        keys = {int(node): bytes.fromhex(value) for node, value in values.items()}
    except (ValueError, TypeError, AttributeError) as exc:
        raise SystemExit(f"invalid RPJ_KEYS_JSON: {exc}") from exc
    if not keys or any(len(key) < 32 for key in keys.values()):
        raise SystemExit("configure RPJ_KEYS_JSON with per-node keys of at least 32 bytes")
    return keys


def make_handler(gateway: StreamGateway):
    async def handler(websocket):
        try:
            if getattr(websocket, "path", "/v1/stream") != "/v1/stream":
                await websocket.close(code=1008, reason="unknown endpoint")
                return
            first = await asyncio.wait_for(websocket.recv(), timeout=10)
            hello = json.loads(first)
            if not isinstance(hello, dict) or hello.get("op") != "subscribe":
                await websocket.close(code=1008, reason="subscribe message required")
                return
            if not gateway.authorize_subscriber(hello.get("token")):
                await websocket.close(code=1008, reason="subscriber authorization failed")
                return
            gateway.clients.add(websocket)
            await websocket.send(json.dumps({
                "type": "rpj.subscribed", "rpj": 1,
                "clients": len(gateway.clients),
                "anchor_crc32": f"{gateway.engine.anchor_hash:08x}",
            }, separators=(",", ":")))
            async for raw in websocket:
                if not isinstance(raw, str) or len(raw.encode("utf-8")) > rp13_rpj.MAX_BODY_BYTES:
                    await websocket.send(json.dumps({"type": "rpj.error", "error": "message_size_limit"}))
                    continue
                try:
                    payload = json.loads(raw)
                    event = gateway.process(payload)
                except (json.JSONDecodeError, UnicodeError):
                    await websocket.send(json.dumps({"type": "rpj.error", "error": "invalid_json"}))
                    continue
                except rp13_rpj.RPJError as exc:
                    await websocket.send(json.dumps({"type": "rpj.error", "error": str(exc), "status": exc.status}))
                    continue
                message = json.dumps(event, separators=(",", ":"))
                # A slow/broken consumer must not stall all peers indefinitely.
                stale = []
                for client in tuple(gateway.clients):
                    try:
                        await asyncio.wait_for(client.send(message), timeout=2)
                    except Exception:
                        stale.append(client)
                for client in stale:
                    gateway.clients.discard(client)
        finally:
            gateway.clients.discard(websocket)

    return handler


async def serve(args):
    anchors = Path(args.anchors).read_bytes()
    if not anchors or len(anchors) % 8:
        raise SystemExit("anchors file must contain whole 8-byte records")
    token = os.environ.get("RPJ_STREAM_READ_TOKEN", "")
    gateway = StreamGateway(anchors, load_keys(), token)
    async with websockets.serve(
        make_handler(gateway), args.host, args.port,
        max_size=rp13_rpj.MAX_BODY_BYTES, ping_interval=20, ping_timeout=20,
    ):
        print(f"RPJ L2 WebSocket listening on ws://{args.host}:{args.port}/v1/stream")
        await asyncio.Future()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--anchors", required=True, help="anchors.bin path")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8766)
    args = parser.parse_args()
    try:
        asyncio.run(serve(args))
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
