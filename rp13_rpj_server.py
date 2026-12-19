"""Small RPJ HTTP gateway for the existing RP-13 StateEngine.

Production mode requires per-node HMAC keys via RPJ_KEYS_JSON. Unsigned L0
traffic is available only when explicitly enabled for a trusted lab/LAN.
"""
from __future__ import annotations

import argparse
import json
import os
import time
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from urllib.parse import urlparse

import rp13_rpj
from rp13_state_engine import StateEngine


def load_keys() -> dict[int, bytes]:
    raw = os.environ.get("RPJ_KEYS_JSON", "{}")
    try:
        values = json.loads(raw)
        return {int(node): bytes.fromhex(value) for node, value in values.items()}
    except (ValueError, TypeError, AttributeError) as exc:
        raise SystemExit(f"invalid RPJ_KEYS_JSON: {exc}") from exc


class Gateway:
    def __init__(self, anchors: bytes, keys: dict[int, bytes],
                 allow_unsigned_l0: bool = False):
        self.engine = StateEngine(anchors)
        self.anchors = anchors
        self.keys = keys
        self.allow_unsigned_l0 = allow_unsigned_l0
        self.cache = rp13_rpj.IdempotencyCache()


def make_handler(gateway: Gateway):
    class Handler(BaseHTTPRequestHandler):
        server_version = "RPJ/1"

        def _send(self, status: int, body: bytes, content_type: str):
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)

        def _json(self, status: int, value):
            self._send(status, json.dumps(value, separators=(",", ":")).encode(),
                       "application/json; charset=utf-8")

        def do_GET(self):
            path = urlparse(self.path).path
            if path == "/v1/health":
                self._json(200, {
                    "rpj": 1, "status": "ok", "unix_s": int(time.time()),
                    "anchor_crc32": f"{self.server.gateway.engine.anchor_hash:08x}",
                })
                return
            prefix = "/v1/tables/"
            if path.startswith(prefix):
                requested = path[len(prefix):].lower()
                actual = f"{self.server.gateway.engine.anchor_hash:08x}"
                if requested != actual:
                    self._json(404, {"error": "table_not_found"})
                    return
                self._send(200, self.server.gateway.anchors,
                           "application/octet-stream")
                return
            self._json(404, {"error": "not_found"})

        def do_POST(self):
            if urlparse(self.path).path != "/v1/frames":
                self._json(404, {"error": "not_found"})
                return
            try:
                length = int(self.headers.get("Content-Length", "0"))
            except ValueError:
                self._json(400, {"error": "invalid_content_length"})
                return
            if length <= 0 or length > rp13_rpj.MAX_BODY_BYTES:
                self._json(413, {"error": "body_size_limit"})
                return
            raw = self.rfile.read(length)
            try:
                payload = json.loads(raw.decode("utf-8"))
                env = rp13_rpj.validate_envelope(
                    payload, keyring=self.server.gateway.keys,
                    require_signature=not self.server.gateway.allow_unsigned_l0,
                )
                cache = self.server.gateway.cache
                now = time.monotonic()
                if cache._items.get(env.envelope_id, 0) > now:
                    self._json(409, {
                        "rpj": 1, "id": env.envelope_id,
                        "results": [{"r": "DUPLICATE"}],
                    })
                    return
                results = rp13_rpj.apply_envelope(env, self.server.gateway.engine)
                cache.seen_or_add(env.envelope_id, now=now)
                failed = [item for item in results if item["r"] != "APPLIED"]
                if failed and len(failed) < len(results):
                    status = 207
                elif not failed:
                    status = 202
                elif any(item["r"] == "DROP_EXPIRED_LEASE" for item in failed):
                    status = 410
                elif any(item["r"] in ("DROP_BAD_ID", "DROP_OUT_OF_BOUNDS") for item in failed):
                    status = 422
                elif any(item["r"] == "DROP_AMBIGUOUS_HOST" for item in failed):
                    status = 409
                else:
                    status = 412
                response = {"rpj": 1, "id": env.envelope_id, "results": results}
                if env.correlation_id is not None:
                    response["c"] = env.correlation_id
                self._json(status, response)
            except UnicodeDecodeError:
                self._json(400, {"error": "body_must_be_utf8"})
            except json.JSONDecodeError:
                self._json(400, {"error": "invalid_json"})
            except rp13_rpj.RPJError as exc:
                self._json(exc.status, {"error": str(exc)})
            except Exception:
                # Do not expose internals or turn unexpected errors into acceptance.
                self._json(500, {"error": "gateway_internal_error"})

        def log_message(self, fmt, *args):
            # Keep default logs concise; deployments should route these to a logger.
            super().log_message(fmt, *args)

    return Handler


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--anchors", required=True, help="anchors.bin path")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8099)
    parser.add_argument(
        "--allow-unsigned-l0", action="store_true",
        help="allow unsigned frames for trusted lab/LAN only; never expose publicly",
    )
    args = parser.parse_args()
    anchors = Path(args.anchors).read_bytes()
    if not anchors or len(anchors) % 8:
        raise SystemExit("anchors file must contain whole 8-byte records")
    keys = load_keys()
    if not args.allow_unsigned_l0 and not keys:
        raise SystemExit("production mode requires RPJ_KEYS_JSON with per-node HMAC keys")
    gateway = Gateway(anchors, keys, args.allow_unsigned_l0)
    server = HTTPServer((args.host, args.port), make_handler(gateway))
    server.gateway = gateway
    print(f"RPJ/1 listening on http://{args.host}:{args.port}")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
