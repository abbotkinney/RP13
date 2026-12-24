"""Read-only projection from the authoritative LWeb map into Graph API views.

This module does not maintain a second topology database and does not infer routes
from arbitrary map relationships. Only explicitly recognized transport observations
are projected as reachability.
"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any


def _timestamp_ms(value: Any) -> str | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    if value < 0:
        return None
    try:
        return datetime.fromtimestamp(value / 1000, tz=timezone.utc).isoformat().replace("+00:00", "Z")
    except (OverflowError, OSError, ValueError):
        return None


def _strings(value: Any) -> list[str]:
    if not isinstance(value, (list, tuple, set)):
        return []
    return sorted({item for item in value if isinstance(item, str) and item})


class LWebGraphTopologyProjection:
    """Project one LWebMapRuntime snapshot into the Graph topology view."""

    def __init__(self, map_runtime: Any):
        if map_runtime is None or not callable(getattr(map_runtime, "snapshot", None)):
            raise TypeError("an LWebMapRuntime-compatible object is required")
        self.map_runtime = map_runtime

    @staticmethod
    def _link_direction(link: dict[str, Any]) -> str | None:
        kind = link.get("kind")
        if kind == "bluebox-one-way-heard":
            return "FORWARD"
        if kind == "sigil-physical-hyperlink":
            metadata = link.get("metadata")
            metadata = metadata if isinstance(metadata, dict) else {}
            negotiation = metadata.get("negotiation")
            negotiation = negotiation if isinstance(negotiation, dict) else {}
            if negotiation.get("bidirectional") is True:
                return "BIDIRECTIONAL"
        return None

    @staticmethod
    def _link_observed_at(link: dict[str, Any]) -> str | None:
        metadata = link.get("metadata")
        metadata = metadata if isinstance(metadata, dict) else {}
        candidates = (
            link.get("last_seen_ms"),
            link.get("last_round_trip_ms"),
            metadata.get("lastHeardMs"),
            metadata.get("lastReceiptMs"),
        )
        for candidate in candidates:
            value = _timestamp_ms(candidate)
            if value is not None:
                return value
        return None

    def snapshot(self, *, include_expired: bool = False) -> dict[str, Any]:
        source = self.map_runtime.snapshot()
        raw_nodes = source.get("nodes", [])
        raw_links = source.get("links", [])
        nodes_by_id = {
            row["id"]: row for row in raw_nodes
            if isinstance(row, dict) and isinstance(row.get("id"), str)
        }
        transports: dict[str, set[str]] = {key: set() for key in nodes_by_id}
        projected_links: list[dict[str, Any]] = []
        partial_reasons: set[str] = set()

        for link in raw_links:
            if not isinstance(link, dict):
                partial_reasons.add("invalid-map-link-record")
                continue
            source_id, target_id = link.get("from"), link.get("to")
            if not isinstance(source_id, str) or not isinstance(target_id, str):
                partial_reasons.add("invalid-map-link-endpoint")
                continue
            if source_id not in nodes_by_id or target_id not in nodes_by_id:
                partial_reasons.add("link-endpoint-not-in-snapshot")
                continue
            kind = link.get("kind")
            if kind == "resource-dependency":
                continue
            direction = self._link_direction(link)
            if direction is None:
                partial_reasons.add("unrecognized-map-link-kind-not-projected")
                continue
            transport = link.get("transport")
            observed_at = self._link_observed_at(link)
            if not isinstance(transport, str) or not transport or observed_at is None:
                partial_reasons.add("transport-link-missing-transport-or-observation-time")
                continue
            expires_at = _timestamp_ms(link.get("expires_at_ms"))
            if link.get("expires_at_ms") is not None and expires_at is None:
                partial_reasons.add("invalid-link-expiry")
            if expires_at is not None and not include_expired:
                expiry_ms = link.get("expires_at_ms")
                import time
                if expiry_ms <= int(time.time() * 1000):
                    continue
            transports[source_id].add(transport)
            transports[target_id].add(transport)
            projected_links.append({
                "fromNodeRef": source_id,
                "toNodeRef": target_id,
                "direction": direction,
                "transport": transport,
                "observedAt": observed_at,
                "expiresAt": expires_at,
            })
        projected_nodes = []
        for peer_id, node in sorted(nodes_by_id.items()):
            last_seen = _timestamp_ms(node.get("last_seen_ms"))
            verification = node.get("trust")
            authorization = node.get("authorization")
            verification = verification if isinstance(verification, str) else "unknown"
            authorization = authorization if isinstance(authorization, str) else "not-authorized"
            peer_transports = sorted(transports[peer_id] | set(_strings(node.get("transports"))))
            projected_nodes.append({
                "nodeRef": peer_id,
                "transports": peer_transports,
                "lastSeen": last_seen,
                "verification": verification,
                "authorization": authorization,
            })

        now = datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")
        complete = not partial_reasons
        return {
            "nodes": projected_nodes,
            "links": projected_links,
            "observedAt": now,
            "complete": complete,
            "partialReasons": sorted(partial_reasons),
        }

