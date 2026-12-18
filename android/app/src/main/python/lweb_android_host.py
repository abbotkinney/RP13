"""Read-only Tailscale-bound HTTP adapter for the existing LWeb Resource Engine."""
from __future__ import annotations

import ipaddress
import json
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from lweb_resource_engine import LWebResourceEngine, ResolvePolicy
from lweb_resource_library import LWebResourceLibrary

_lock = threading.RLock()
_server = None
_library = None
_engine = None


def _json_bytes(value) -> bytes:
    return json.dumps(value, sort_keys=True, separators=(",", ":")).encode("utf-8")


def _open_engine(root: str):
    global _library, _engine
    _library = LWebResourceLibrary(Path(root) / "resource-library")
    _engine = LWebResourceEngine(library=_library)
    # Prototype namespace only. Production must install a real verifier.
    _engine.register_namespace("venice", allow_unsigned=True)
    return _engine


class _Handler(BaseHTTPRequestHandler):
    server_version = "LWebNode/0.1"

    def log_message(self, fmt, *args):
        return

    def _send(self, status: int, body: bytes, content_type="application/json"):
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        parsed = urlsplit(self.path)
        if parsed.path == "/v1/health":
            with _lock:
                stats = _library.stats() if _library is not None else {}
            self._send(200, _json_bytes({
                "service": "lweb-resource-node", "api": 1, "status": "ready",
                "storage": stats, "rp13_wire_changed": False,
            }))
            return

        if parsed.path == "/v1/catalog":
            with _lock:
                entries = []
                if _engine is not None:
                    for versions in _engine.manifests.values():
                        if versions:
                            manifest = max(versions, key=lambda item: item.revision)
                            entries.append({
                                "name": manifest.canonical_name, "rid": manifest.rid,
                                "revision": manifest.revision, "cid": manifest.cid,
                                "size": manifest.size, "media_type": manifest.media_type,
                                "publisher": manifest.publisher,
                            })
            entries.sort(key=lambda item: item["name"])
            self._send(200, _json_bytes({"count": len(entries), "resources": entries}))
            return

        if parsed.path == "/v1/resource":
            name = parse_qs(parsed.query, keep_blank_values=True).get("name", [""])[0]
            with _lock:
                if _engine is None:
                    self._send(503, _json_bytes({"error": "engine_unavailable"}))
                    return
                result = _engine.resolve(
                    name, now_s=int(time.time()),
                    policy=ResolvePolicy(allow_unverified=True),
                )
            if result.status.value not in ("FOUND_LOCAL_CURRENT", "FOUND_LOCAL_STALE"):
                self._send(404, _json_bytes({
                    "status": result.status.value, "detail": result.detail,
                }))
                return
            self.send_response(200)
            self.send_header("Content-Type", result.media_type or "application/octet-stream")
            self.send_header("Content-Length", str(len(result.body)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-LWeb-RID", result.rid or "")
            self.send_header("X-LWeb-CID", result.cid or "")
            self.send_header("X-LWeb-Revision", str(result.revision or 0))
            self.end_headers()
            self.wfile.write(result.body)
            return
        self._send(404, _json_bytes({"error": "not_found"}))

    def do_POST(self):
        self._send(405, _json_bytes({"error": "read_only_api"}))

    do_PUT = do_POST
    do_DELETE = do_POST


def start_server(root: str, bind_host: str, port: int = 8765) -> str:
    """Bind only to a supplied Tailscale IPv4 address in 100.64.0.0/10."""
    global _server
    try:
        address = ipaddress.ip_address(bind_host)
    except ValueError as exc:
        raise ValueError("host must be a Tailscale IPv4 address") from exc
    if address.version != 4 or address not in ipaddress.ip_network("100.64.0.0/10"):
        raise ValueError("host must be inside the Tailscale IPv4 range 100.64.0.0/10")
    with _lock:
        if _server is not None:
            return "already-running"
        _open_engine(root)
        server = ThreadingHTTPServer((bind_host, int(port)), _Handler)
        server.daemon_threads = True
        threading.Thread(target=server.serve_forever, name="lweb-http", daemon=True).start()
        _server = server
        return "listening:%s:%s" % server.server_address


def stop_server() -> None:
    global _server, _library, _engine
    with _lock:
        server, library = _server, _library
        _server = _library = _engine = None
    if server is not None:
        server.shutdown()
        server.server_close()
    if library is not None:
        library.close()
