"""Mount R-LINK collector routes in the single L-Web HTTP process.

Every request and response uses the L-Web Nozzle. Collector gateway tokens are
mapped to already-enrolled RP13 node identities; a collector gateway ID is not
itself an authenticated RP13 identity.
"""
from __future__ import annotations

import json
import os
import time
from pathlib import Path

from . import collector


def _now_ms() -> int:
    return int(time.monotonic() * 1000)


class _MeteredCollectorRequest(collector.Handler):
    def __init__(self, outer, gateway_node_ids):
        self._outer = outer
        self._gateway_node_ids = gateway_node_ids
        self._identity = None
        self._body_bytes = 0
        self._blocked = False

    def __getattr__(self, name):
        return getattr(self._outer, name)

    def send_json(self, code, obj):
        if self._blocked:
            self._outer._send(429, b"", "application/json; charset=utf-8", charge=False)
            return
        self._outer._json(code, obj, identity=self._identity)

    def body(self):
        try:
            length = int(self.headers.get("Content-Length", "0"))
        except (TypeError, ValueError):
            raise ValueError("invalid_content_length")
        if length < 0 or length > collector.MAX_BODY:
            raise ValueError("body limit exceeded")
        shared = self._outer.server.gateway.nozzle.admit_ingress(
            None, frames=1, byte_count=length, now_ms=_now_ms(),
        )
        if not shared.allowed:
            self._blocked = True
            raise ValueError("nozzle_blocked")
        self._body_bytes = length
        return collector.Handler.body(self)

    def gateway_auth(self, gateway_id):
        if not collector.Handler.gateway_auth(self, gateway_id):
            return False
        node_id = self._gateway_node_ids.get(gateway_id)
        if node_id is None or node_id not in self._outer.server.gateway.keys:
            return False
        decision = self._outer.server.gateway.nozzle.admit_ingress(
            node_id, frames=1, byte_count=self._body_bytes, now_ms=_now_ms(),
        )
        if not decision.allowed:
            self._blocked = True
            return False
        self._identity = node_id
        return True

    def sse(self):
        # SSE writes directly to wfile. Keep it closed until chunk-level
        # egress accounting is implemented rather than bypassing the Nozzle.
        return self.send_json(
            501, {"error": "streaming_not_enabled_until_nozzle_metering"},
        )


class RLinkCollectorAdapter:
    """In-process collector API adapter; never starts its own HTTP server."""

    def __init__(self, gateway):
        self.gateway = gateway
        raw = os.environ.get("RLINK_GATEWAY_NODE_IDS_JSON", "{}")
        try:
            values = json.loads(raw)
            if not isinstance(values, dict):
                raise ValueError("expected an object")
            self.gateway_node_ids = {
                str(gateway_id): int(str(node_id), 0)
                for gateway_id, node_id in values.items()
            }
        except (ValueError, TypeError, AttributeError) as exc:
            raise ValueError(f"invalid RLINK_GATEWAY_NODE_IDS_JSON: {exc}") from exc

        for gateway_id, node_id in self.gateway_node_ids.items():
            if not gateway_id or not 1 <= node_id <= 0xFEFF:
                raise ValueError("gateway mappings require a gateway ID and unicast RP13 node ID")
            if node_id not in gateway.keys:
                raise ValueError(
                    f"R-LINK gateway {gateway_id!r} maps to node {node_id} "
                    "without an enrolled RPJ key"
                )

        token_hashes = collector.token_map()
        if not isinstance(token_hashes, dict):
            raise ValueError("RLINK_GATEWAY_TOKEN_SHA256 must be an object")
        if any(gateway_id not in self.gateway_node_ids for gateway_id in token_hashes):
            raise ValueError("every configured R-LINK gateway token must map to an enrolled RP13 node")

        self.db_path = Path(os.environ.get(
            "RLINK_DB_PATH", str(gateway.resource_root / "rlink.sqlite3")
        ))
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        collector.DB = str(self.db_path)

    def _charge_shared(self, outer):
        decision = self.gateway.nozzle.admit_ingress(
            None, frames=1, byte_count=0, now_ms=_now_ms(),
        )
        if not decision.allowed:
            outer._send(429, b"", "application/json; charset=utf-8", charge=False)
            return False
        return True

    def dispatch(self, outer, method):
        path = outer.path.split("?", 1)[0]
        if path == "/" or (method == "GET" and path == "/api/v1/events"):
            proxy = _MeteredCollectorRequest(outer, self.gateway_node_ids)
            if not self._charge_shared(outer):
                return
            if path == "/":
                proxy.send_json(404, {"error": "not_found"})
            else:
                proxy.sse()
            return
        if method == "GET" and not self._charge_shared(outer):
            return
        proxy = _MeteredCollectorRequest(outer, self.gateway_node_ids)
        if method == "GET":
            collector.Handler.do_GET(proxy)
        elif method == "POST":
            collector.Handler.do_POST(proxy)
        else:
            outer._json(405, {"error": "method_not_allowed"})
