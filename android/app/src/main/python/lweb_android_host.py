"""Private Tailscale LWeb node: Resource Engine + canonical RP13 + map projection.

The tailnet listener is read-only. Frame ingestion is loopback-only so a native
transport adapter on this phone can submit received RP13 frames without exposing
an unauthenticated write endpoint to other tailnet devices.
"""
from __future__ import annotations

import ipaddress
import json
import secrets
import struct
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from gen_anchors import MIN_LAT, MAX_LAT, MIN_LON, MAX_LON, build_anchor_grid
from lweb_resource_engine import LWebResourceEngine, ResolvePolicy
from lweb_resource_library import LWebResourceLibrary
from lweb_map_ui import HTML as MAP_HTML
from lweb_map_runtime import LWebMapRuntime
from rp13_engine import UnifiedRP13Engine
import rp13_codec

_lock = threading.RLock()
_servers = []
_library = None
_resource_engine = None
_rp13_engine = None
_map_runtime = None
_local_node_id = None
_host_started_at = time.monotonic()


def _json_bytes(value) -> bytes:
    return json.dumps(value, sort_keys=True, separators=(",", ":")).encode("utf-8")


def _build_anchor_bytes() -> bytes:
    anchors, _dlat, _dlon, _cols, _rows = build_anchor_grid(
        MIN_LAT, MAX_LAT, MIN_LON, MAX_LON
    )
    return b"".join(
        struct.pack(">ii", int(item["lat_e7"]), int(item["lon_e7"]))
        for item in anchors
    )


def _load_node_id(root: str) -> int:
    path = Path(root) / "node_id.bin"
    try:
        raw = path.read_bytes()
        if len(raw) == 2:
            value = int.from_bytes(raw, "big")
            if 1 <= value <= 0xFFFE:
                return value
    except OSError:
        pass
    value = secrets.randbelow(0xFFFE) + 1
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(value.to_bytes(2, "big"))
    return value


def _open_engine(root: str):
    global _library, _resource_engine, _rp13_engine, _map_runtime, _local_node_id, _host_started_at
    _library = LWebResourceLibrary(Path(root) / "resource-library")
    _resource_engine = LWebResourceEngine(library=_library)
    # Development namespace only. Production must install the real verifier.
    _resource_engine.register_namespace("venice", allow_unsigned=True)
    _rp13_engine = UnifiedRP13Engine(_build_anchor_bytes())
    _map_runtime = LWebMapRuntime(_rp13_engine, _resource_engine)
    _local_node_id = _load_node_id(root)
    _host_started_at = time.monotonic()
    _map_runtime.nodes[f"local:{_local_node_id}"] = {
        "id": f"local:{_local_node_id}", "label": f"This phone ({_local_node_id})",
        "kind": "lweb-local-node", "source": "local-host",
        "source_record_id": str(_local_node_id), "evidence": "observed",
        "memory": "operational", "trust": "local-host",
        "availability": "online", "authorization": "not-authorized",
    }
    return _resource_engine


class _Handler(BaseHTTPRequestHandler):
    server_version = "LWebNode/0.2"

    def log_message(self, fmt, *args):
        return

    def _cors_origin(self):
        origin = self.headers.get("Origin")
        try:
            loopback = ipaddress.ip_address(self.client_address[0]).is_loopback
        except ValueError:
            loopback = False
        if loopback and origin == "https://canoe-stateless.onrender.com":
            return origin
        return None

    def _send(self, status: int, body: bytes, content_type="application/json"):
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        origin = self._cors_origin()
        if origin:
            self.send_header("Access-Control-Allow-Origin", origin)
            self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
            self.send_header("Access-Control-Allow-Headers", "Content-Type, X-LWeb-Transport-Peer")
            self.send_header("Access-Control-Allow-Private-Network", "true")
            self.send_header("Vary", "Origin")
        self.end_headers()
        self.wfile.write(body)

    def do_OPTIONS(self):
        if self._cors_origin() is None:
            self._send(403, _json_bytes({"error": "cors_origin_not_allowed"}))
            return
        self.send_response(204)
        self.send_header("Access-Control-Allow-Origin", "https://canoe-stateless.onrender.com")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type, X-LWeb-Transport-Peer")
        self.send_header("Access-Control-Allow-Private-Network", "true")
        self.send_header("Access-Control-Max-Age", "600")
        self.send_header("Vary", "Origin")
        self.send_header("Content-Length", "0")
        self.end_headers()

    def do_GET(self):
        parsed = urlsplit(self.path)
        if parsed.path in ("/map", "/v1/map-ui"):
            self._send(200, MAP_HTML.encode("utf-8"), "text/html; charset=utf-8")
            return

        if parsed.path == "/v1/hello":
            with _lock:
                if _rp13_engine is None or _local_node_id is None:
                    self._send(503, _json_bytes({"error": "rp13_engine_unavailable"}))
                    return
                frame = rp13_codec.pack_hello(
                    _local_node_id, 0, _rp13_engine.anchor_hash,
                    int(time.monotonic() - _host_started_at),
                )
            self._send(200, _json_bytes({
                "node_id": _local_node_id, "frame_length": len(frame),
                "frame_hex": frame.hex(), "profile": "rp13-v1",
            }))
            return

        if parsed.path == "/v1/health":
            with _lock:
                stats = _library.stats() if _library is not None else {}
                node_count = len(_map_runtime.snapshot()["nodes"]) if _map_runtime else 0
                map_revision = _map_runtime.revision if _map_runtime else 0
            self._send(200, _json_bytes({
                "service": "lweb-resource-node", "api": 1, "status": "ready",
                "storage": stats, "rp13_engine": "ready",
                "map_revision": map_revision, "node_count": node_count,
                "local_node_id": _local_node_id, "ble_transport": "native-gatt-adapter",
                "rp13_wire_changed": False,
            }))
            return

        if parsed.path == "/v1/map":
            with _lock:
                if _map_runtime is None:
                    self._send(503, _json_bytes({"error": "map_runtime_unavailable"}))
                    return
                snapshot = _map_runtime.snapshot()
            self._send(200, _json_bytes(snapshot))
            return

        if parsed.path == "/v1/catalog":
            with _lock:
                entries = []
                if _resource_engine is not None:
                    for versions in _resource_engine.manifests.values():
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
                if _resource_engine is None:
                    self._send(503, _json_bytes({"error": "engine_unavailable"}))
                    return
                result = _resource_engine.resolve(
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
        if urlsplit(self.path).path != "/v1/rp13/frame":
            self._send(404, _json_bytes({"error": "not_found"}))
            return
        try:
            remote = ipaddress.ip_address(self.client_address[0])
        except ValueError:
            self._send(403, _json_bytes({"error": "invalid_peer_address"}))
            return
        if not remote.is_loopback:
            self._send(403, _json_bytes({"error": "frame_ingress_loopback_only"}))
            return
        try:
            length = int(self.headers.get("Content-Length", "0"))
        except ValueError:
            length = 0
        if length != 13:
            self._send(400, _json_bytes({"error": "rp13_frame_must_be_13_bytes"}))
            return
        frame = self.rfile.read(13)
        if len(frame) != 13:
            self._send(400, _json_bytes({"error": "incomplete_frame"}))
            return
        peer_context = None
        peer_header = self.headers.get("X-LWeb-Transport-Peer")
        if peer_header:
            try:
                peer_context = int(peer_header, 0)
                if not 0 <= peer_context <= 0xFFFF:
                    raise ValueError
            except ValueError:
                self._send(400, _json_bytes({"error": "invalid_transport_peer"}))
                return
        with _lock:
            if _map_runtime is None:
                self._send(503, _json_bytes({"error": "map_runtime_unavailable"}))
                return
            result = _map_runtime.process_frame(
                frame, now_ms=int(time.monotonic() * 1000),
                peer_context=peer_context, profile="rp13-v1",
            )
        engine_result = result.engine_result
        status = 200 if engine_result.accepted else 422
        self._send(status, _json_bytes({
            "accepted": engine_result.accepted,
            "reason": engine_result.reason,
            "map_revision": result.map_revision,
            "observation_id": result.observation_id,
            "peer_context_is_authentication": False,
        }))

    do_PUT = do_POST
    do_DELETE = do_POST


def start_server(root: str, bind_host: str, port: int = 8765) -> str:
    """Serve read-only APIs on Tailscale and local frame ingress on loopback."""
    global _servers
    try:
        address = ipaddress.ip_address(bind_host)
    except ValueError as exc:
        raise ValueError("host must be a Tailscale IPv4 address") from exc
    if address.version != 4 or address not in ipaddress.ip_network("100.64.0.0/10"):
        raise ValueError("host must be inside the Tailscale IPv4 range 100.64.0.0/10")
    with _lock:
        if _servers:
            return "already-running"
        _open_engine(root)
        tailnet_server = ThreadingHTTPServer((bind_host, int(port)), _Handler)
        loopback_server = ThreadingHTTPServer(("127.0.0.1", int(port)), _Handler)
        for server in (tailnet_server, loopback_server):
            server.daemon_threads = True
            threading.Thread(
                target=server.serve_forever, name="lweb-http", daemon=True
            ).start()
        _servers = [tailnet_server, loopback_server]
        return "listening:%s:%s+loopback" % tailnet_server.server_address


def stop_server() -> None:
    global _servers, _library, _resource_engine, _rp13_engine, _map_runtime, _local_node_id
    with _lock:
        servers, library = _servers, _library
        _servers = []
        _library = _resource_engine = _rp13_engine = _map_runtime = _local_node_id = None
    for server in servers:
        server.shutdown()
        server.server_close()
    if library is not None:
        library.close()
