"""Executable GraphQL schema bindings for the in-process LWeb Graph runtime.

This module provides a graphql-core schema and resolvers. HTTP/WebSocket serving
remains the responsibility of the embedding gateway; this module does not open a
second network listener or invent an authentication mechanism.
"""
from __future__ import annotations

import base64
from dataclasses import asdict, is_dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, AsyncIterator

from .runtime import GraphAdmissionError, LWebGraphRuntime


def _event_view(event: Any) -> dict[str, Any]:
    if is_dataclass(event):
        value = asdict(event)
    else:
        value = dict(event)
    return {
        "topic": {"namespace": value["topic"][0], "name": value["topic"][1]}
        if isinstance(value.get("topic"), tuple) else value.get("topic"),
        "kind": value.get("kind"),
        "payload": _encode_bytes(value.get("payload")),
        "contentType": value.get("content_type", value.get("contentType")),
        "createdAt": value.get("created_at", value.get("createdAt")),
        "expiresAt": value.get("expires_at", value.get("expiresAt")),
        "publisherPid": value.get("publisher_pid", value.get("publisherPid")),
        "proof": value.get("proof"),
    }


def _delivery_view(delivery: Any) -> dict[str, Any]:
    return {
        "phase": delivery.phase,
        "event": _event_view(delivery.event) if delivery.event is not None else None,
        "cursor": delivery.cursor,
        "detail": delivery.detail,
    }


def _decode_bytes(value: str) -> bytes:
    if not isinstance(value, str):
        raise GraphAdmissionError("Bytes input must be base64url text")
    try:
        return base64.urlsafe_b64decode(value + "=" * (-len(value) % 4))
    except (ValueError, TypeError):
        raise GraphAdmissionError("invalid base64url Bytes input") from None


def _encode_bytes(value: bytes | str) -> str:
    # Event views are already encoded at the resolver boundary; scalar output
    # may therefore receive either the internal bytes or an encoded string.
    if isinstance(value, str):
        return value
    if not isinstance(value, (bytes, bytearray, memoryview)):
        raise GraphAdmissionError("Bytes output must be bytes-like")
    return base64.urlsafe_b64encode(bytes(value)).decode("ascii").rstrip("=")


def build_graphql_schema(runtime: LWebGraphRuntime):
    """Build a graphql-core GraphQLSchema bound to one host-owned Graph runtime."""
    try:
        from graphql import build_schema
        from graphql.language import StringValueNode
    except ImportError as exc:
        raise RuntimeError(
            "install requirements-graph.txt to enable the LWeb GraphQL executor"
        ) from exc

    schema_path = Path(__file__).with_name("schema.graphql")
    schema = build_schema(schema_path.read_text(encoding="utf-8"))

    def scalar_string(name: str, *, serialize=None, parse_value=None):
        scalar = schema.type_map[name]
        scalar.serialize = serialize or (lambda value: value)
        scalar.parse_value = parse_value or (lambda value: value)
        scalar.parse_literal = lambda node, variables=None: (
            (parse_value or (lambda value: value))(node.value)
            if isinstance(node, StringValueNode) else None
        )

    scalar_string("Bytes", serialize=_encode_bytes, parse_value=_decode_bytes)
    scalar_string("DateTime", serialize=lambda value: value, parse_value=lambda value: value)
    scalar_string("GraphCursor", serialize=str, parse_value=str)

    subscriptions: dict[str, tuple[str, ...] | None] = {}

    async def graph_query(_root, info, input):
        result = await runtime.query(
            input["topic"], after=input.get("after"), limit=input.get("limit", 100),
            kinds=input.get("kinds"),
        )
        result["events"] = [_event_view(event) for event in result["events"]]
        return result

    def discover(_root, info, input):
        if input.get("topic") is not None or input.get("namespace") is not None:
            raise GraphAdmissionError("filtered discovery is not supported by this topology projection")
        return runtime.discover(limit=input.get("limit", 100))

    def topology(_root, info, input=None):
        input = input or {}
        if input.get("namespace") is not None:
            raise GraphAdmissionError("namespace-filtered topology is not supported")
        return runtime.topology_snapshot(include_expired=input.get("includeExpired", False))

    async def publish(_root, info, input):
        event = dict(input)
        event["payload"] = input["payload"]
        receipt = await runtime.publish(event)
        return {
            "status": receipt["status"],
            "evaluatedAt": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
            "peerReceiptCount": receipt.get("peerReceiptCount", 0),
            "rejectionCode": None,
            "detail": "duplicate event" if receipt.get("duplicate") else None,
        }

    async def open_subscription(_root, info, input):
        if input.get("history", "NONE") != "NONE" or input.get("after") is not None:
            raise GraphAdmissionError("subscription history replay is not implemented")
        sid = await runtime.open_subscription(input["topic"])
        subscriptions[sid] = tuple(input["kinds"]) if input.get("kinds") else None
        return {"subscriptionId": sid, "initialCursor": None, "historyRequested": False}

    async def close_subscription(_root, info, subscriptionId):
        subscriptions.pop(subscriptionId, None)
        return {"closed": await runtime.close_subscription(subscriptionId)}

    async def subscribe_events(_root, info, subscriptionId, after=None) -> AsyncIterator[dict[str, Any]]:
        if after is not None:
            raise GraphAdmissionError("subscription history replay is not implemented")
        kinds = subscriptions.get(subscriptionId)
        while True:
            delivery = await runtime.next_delivery(subscriptionId)
            if delivery.phase == "CLOSED":
                yield _delivery_view(delivery)
                return
            if delivery.event is not None and kinds and delivery.event.kind not in kinds:
                continue
            yield _delivery_view(delivery)

    schema.type_map["Query"].fields["graphQuery"].resolve = graph_query
    schema.type_map["Query"].fields["discover"].resolve = discover
    schema.type_map["Query"].fields["topology"].resolve = topology
    schema.type_map["Mutation"].fields["publish"].resolve = publish
    schema.type_map["Mutation"].fields["openSubscription"].resolve = open_subscription
    schema.type_map["Mutation"].fields["closeSubscription"].resolve = close_subscription
    schema.type_map["Subscription"].fields["graphEvents"].subscribe = subscribe_events
    schema.type_map["Subscription"].fields["graphEvents"].resolve = lambda delivery, info, **_args: delivery
    return schema
