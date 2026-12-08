"""Gateway-side RP-13 action/event router.

The router translates already-admitted WEB_ACTION frames into configured external
adapter invocations and external events into host-attributed WEB_PATCH_EX frames.
It does not implement HTTP/MQTT/CoAP clients; those are injected adapter callbacks.
"""
from __future__ import annotations

from dataclasses import dataclass
import json
from pathlib import Path
from typing import Any, Callable, Iterable

import rp13_codec as codec
from rp13_state_engine import ApplyOutcome, ApplyResult, StateEngine


@dataclass(frozen=True)
class Route:
    route_id: str
    host_node_id: int
    page_id: int
    btn_id: int
    protocol: str
    destination: str
    method: str = ""
    event_slots: dict[str, int] | None = None
    token_map: dict[str, str] | None = None
    single_flight: bool = True


@dataclass(frozen=True)
class Dispatch:
    outcome: ApplyOutcome
    route: Route | None = None
    invocation: dict[str, Any] | None = None
    error: str | None = None


class GatewayRouter:
    """Static route map plus adapter hooks; protocol semantics remain in the RFC."""

    SUPPORTED = {"webhook", "mqtt", "coap", "sse", "websocket", "rss", "activitypub"}

    def __init__(self, engine: StateEngine, routes: Iterable[Route] = (),
                 adapters: dict[str, Callable[[Route, dict[str, Any]], Any]] | None = None):
        self.engine = engine
        self.routes: dict[tuple[int, int, int], Route] = {}
        self.adapters = dict(adapters or {})
        self.pending: dict[tuple[int, int, int, int], str] = {}
        self._correlation_counter = 0
        for route in routes:
            self.add_route(route)

    def add_route(self, route: Route) -> None:
        if route.protocol not in self.SUPPORTED:
            raise ValueError(f"unsupported gateway protocol: {route.protocol}")
        if not (1 <= route.host_node_id <= 0xFFFE and
                1 <= route.page_id <= 0xFF and 1 <= route.btn_id <= 0xFF):
            raise ValueError("route IDs are outside RP-13 v1 ranges")
        if route.protocol in {"mqtt", "sse", "websocket", "rss", "activitypub"} and not route.destination:
            raise ValueError("route destination/topic/feed is required")
        key = (route.host_node_id, route.page_id, route.btn_id)
        if key in self.routes:
            raise ValueError(f"duplicate route key: {key}")
        slots = route.event_slots or {}
        if any(not key or not 1 <= int(slot) <= 255 for key, slot in slots.items()):
            raise ValueError("event slot mapping requires names and slot IDs in 1..255")
        self.routes[key] = route

    def handle_action(self, frame: bytes, now_ms: int, peer_ctx=None) -> Dispatch:
        """Admit the frame first, then resolve the exact host/page/button route."""
        outcome = self.engine.apply_frame(frame, now_ms, peer_ctx)
        if outcome.reason is not ApplyResult.APPLIED or outcome.opcode != codec.OP_WEB_ACTION:
            return Dispatch(outcome=outcome)
        action = outcome.value or {}
        key = (int(outcome.node_id), int(outcome.page_id), int(action["action_id"]))
        route = self.routes.get(key)
        if route is None:
            return Dispatch(outcome=outcome, error=f"no route configured for {key}")
        sender_id = int(action["sender_id"])
        flight_key = (sender_id, route.host_node_id, route.page_id, route.btn_id)
        if route.single_flight and flight_key in self.pending:
            return Dispatch(outcome=outcome, route=route,
                            error="request already pending for sender/page/button; v1 has no request ID")
        self._correlation_counter += 1
        correlation = f"rp13-{self._correlation_counter:08x}"
        self.pending[flight_key] = correlation
        invocation = {
            "correlation_id": correlation,
            "sender_id": sender_id,
            "host_node_id": route.host_node_id,
            "page_id": route.page_id,
            "btn_id": route.btn_id,
            "arg_bytes": bytes(action.get("args", b"")).split(b"\\x00", 1)[0],
            "protocol": route.protocol,
            "destination": route.destination,
            "method": route.method,
        }
        adapter = self.adapters.get(route.protocol)
        if adapter is not None:
            invocation["adapter_result"] = adapter(route, invocation)
        return Dispatch(outcome=outcome, route=route, invocation=invocation)

    def complete(self, route: Route, sender_id: int, correlation_id: str) -> bool:
        """Release the gateway-local single-flight slot after callback/timeout."""
        key = (int(sender_id), route.host_node_id, route.page_id, route.btn_id)
        if self.pending.get(key) != correlation_id:
            return False
        del self.pending[key]
        return True

    def event_frames(self, route_id: str, fields: dict[str, Any]) -> list[bytes]:
        """Map an inbound adapter event to independent 0x23 slot updates."""
        route = next((r for r in self.routes.values() if r.route_id == route_id), None)
        if route is None:
            raise KeyError(f"unknown route_id: {route_id}")
        page = self.engine.pages.get((route.host_node_id, route.page_id))
        if page is None:
            raise ValueError("target host/page lease is absent or expired")
        template = self.engine.templates.get(page.template_id)
        if template is None:
            raise ValueError("target page template is not installed")
        frames: list[bytes] = []
        for field_name, slot_id in (route.event_slots or {}).items():
            if field_name not in fields:
                continue
            if slot_id not in template.slots:
                raise ValueError(f"slot {slot_id} is not registered by page template")
            raw_value = str(fields[field_name])
            raw_value = (route.token_map or {}).get(raw_value, raw_value)
            encoded = raw_value.encode("utf-8")
            if len(encoded) > 8:
                raise ValueError(
                    f"field {field_name!r} exceeds eight UTF-8 bytes; use a dictionary token or separate slot"
                )
            frames.append(codec.pack_web_patch_ex(
                route.host_node_id, route.page_id, slot_id, raw_value
            ))
        return frames


def load_route_map(path: str | Path) -> list[Route]:
    """Load deployment routing configuration; never changes the wire contract."""
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    if data.get("version") != 1 or not isinstance(data.get("routes"), list):
        raise ValueError("route map must declare version 1 and a routes array")
    routes = []
    for item in data["routes"]:
        routes.append(Route(
            route_id=str(item["route_id"]),
            host_node_id=int(item["host_node_id"]),
            page_id=int(item["page_id"]),
            btn_id=int(item["btn_id"]),
            protocol=str(item["protocol"]).lower(),
            destination=str(item.get("destination", "")),
            method=str(item.get("method", "")),
            event_slots={str(k): int(v) for k, v in item.get("event_slots", {}).items()},
            token_map={str(k): str(v) for k, v in item.get("token_map", {}).items()},
            single_flight=bool(item.get("single_flight", True)),
        ))
    return routes
