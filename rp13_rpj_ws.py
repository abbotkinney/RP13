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
from rp13_rpj_sessions import RPJSessionIssuer, SessionError
from rp13_state_engine import StateEngine


class StreamGateway:
    def __init__(self, anchors: bytes, keys: dict[int, bytes], read_token: str, session_issuer=None):
        if not read_token and session_issuer is None:
            raise ValueError("configure RPJ_SESSION_SECRET or RPJ_STREAM_READ_TOKEN")
        self.engine = StateEngine(anchors)
        self.keys = keys
        self.read_token = read_token
        self.session_issuer = session_issuer
        self.cache = rp13_rpj.IdempotencyCache()
        self.clients: dict = {}

    def authorize_subscriber(self, token: object):
        if self.session_issuer is not None:
            try:
                return self.session_issuer.verify(token, scope="read")
            except SessionError:
                pass
        if isinstance(token, str) and self.read_token and hmac.compare_digest(token, self.read_token):
            return {"gateway_id": None, "node_id": None}
        return None

    def process(self, payload: object, claims=None) -> dict:
        """Validate and apply one envelope; session identity is carrier authority."""
        env = rp13_rpj.validate_envelope(payload, keyring=self.keys, require_signature=True)
        if claims is None or isinstance(claims, dict) or "publish" not in claims.scopes or env.node_id != claims.node_id:
            raise rp13_rpj.RPJError("session cannot publish for this RP-13 node", 403)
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


async def relay_signal(websocket, payload: dict, gateway: StreamGateway):
    claims = gateway.clients.get(websocket)
    sender = getattr(claims, "gateway_id", None) if claims is not None and not isinstance(claims, dict) else (claims or {}).get("gateway_id")
    if sender is None or isinstance(claims, dict) or "signal" not in claims.scopes:
        await websocket.send(json.dumps({"type": "rpj.error", "error": "identity_session_required_for_rendezvous"}))
        return
    op = payload.get("op")
    if op == "announce":
        announcement = payload.get("announcement")
        if not isinstance(announcement, dict) or announcement.get("gateway_id") != sender:
            await websocket.send(json.dumps({"type": "rpj.error", "error": "announcement_identity_mismatch"}))
            return
        message = {"type": "rpj.peer", "op": "announce", "from": sender, "announcement": announcement}
        recipients = [client for client, info in gateway.clients.items() if client is not websocket and (getattr(info, "gateway_id", None) if not isinstance(info, dict) else info.get("gateway_id")) is not None]
    else:
        target = payload.get("to")
        if isinstance(target, bool) or not isinstance(target, int) or target == sender:
            await websocket.send(json.dumps({"type": "rpj.error", "error": "invalid_signal_target"}))
            return
        if op not in ("offer", "answer", "ice", "close"):
            await websocket.send(json.dumps({"type": "rpj.error", "error": "invalid_signal_operation"}))
            return
        recipients = [client for client, info in gateway.clients.items() if (getattr(info, "gateway_id", None) if not isinstance(info, dict) else info.get("gateway_id")) == target]
        if not recipients:
            await websocket.send(json.dumps({"type": "rpj.error", "error": "peer_not_online"}))
            return
        message = {k: v for k, v in payload.items() if k in ("op", "to", "candidate", "description", "announcement", "signature")}
        message["from"] = sender
        message["type"] = "rpj.signal"
    encoded = json.dumps(message, separators=(",", ":"))
    if len(encoded.encode("utf-8")) > 64 * 1024:
        await websocket.send(json.dumps({"type": "rpj.error", "error": "signal_size_limit"}))
        return
    for client in recipients:
        try:
            await asyncio.wait_for(client.send(encoded), timeout=2)
        except Exception:
            gateway.clients.pop(client, None)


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
            claims = gateway.authorize_subscriber(hello.get("token"))
            if not claims:
                await websocket.close(code=1008, reason="subscriber authorization failed")
                return
            gateway_id = getattr(claims, "gateway_id", None) if not isinstance(claims, dict) else None
            if gateway_id is not None and any(
                (getattr(info, "gateway_id", None) if not isinstance(info, dict) else None) == gateway_id
                for info in gateway.clients.values()
            ):
                await websocket.close(code=1008, reason="gateway identity already connected")
                return
            gateway.clients[websocket] = claims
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
                    if isinstance(payload, dict) and payload.get("op") in ("announce", "offer", "answer", "ice", "close"):
                        await relay_signal(websocket, payload, gateway)
                        continue
                    event = gateway.process(payload, claims)
                except (json.JSONDecodeError, UnicodeError):
                    await websocket.send(json.dumps({"type": "rpj.error", "error": "invalid_json"}))
                    continue
                except rp13_rpj.RPJError as exc:
                    await websocket.send(json.dumps({"type": "rpj.error", "error": str(exc), "status": exc.status}))
                    continue
                message = json.dumps(event, separators=(",", ":"))
                # A slow/broken consumer must not stall all peers indefinitely.
                stale = []
                for client in tuple(gateway.clients.keys()):
                    try:
                        await asyncio.wait_for(client.send(message), timeout=2)
                    except Exception:
                        stale.append(client)
                for client in stale:
                    gateway.clients.pop(client, None)
        finally:
            gateway.clients.pop(websocket, None)

    return handler


async def serve(args):
    anchors = Path(args.anchors).read_bytes()
    if not anchors or len(anchors) % 8:
        raise SystemExit("anchors file must contain whole 8-byte records")
    token = os.environ.get("RPJ_STREAM_READ_TOKEN", "")
    session_issuer = None
    secret_hex = os.environ.get("RPJ_SESSION_SECRET", "")
    if secret_hex:
        try:
            session_issuer = RPJSessionIssuer(bytes.fromhex(secret_hex), {}, store_path=os.environ.get("RPJ_SESSION_DB", "rpj_sessions.sqlite3"))
        except ValueError as exc:
            raise SystemExit(f"invalid RPJ_SESSION_SECRET: {exc}") from exc
    allowed_origins = [value.strip() for value in os.environ.get("RPJ_BROWSER_ORIGINS", "").split(",") if value.strip()]
    if session_issuer is not None and not allowed_origins:
        raise SystemExit("RPJ_BROWSER_ORIGINS must list exact HTTPS Canoe origins when browser sessions are enabled")
    gateway = StreamGateway(anchors, load_keys(), token, session_issuer)
    async with websockets.serve(
        make_handler(gateway), args.host, args.port, origins=allowed_origins or None,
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
