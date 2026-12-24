"""LWeb Graph's internal libp2p GossipSub transport adapter.

This module deliberately does not define topic canonicalization, event serialization,
publisher credentials, or signatures. Those are injected from the LWeb Graph profile.
A topic validator runs before GossipSub forwards a received message.
"""
from __future__ import annotations

import inspect
from collections.abc import Awaitable, Callable
from typing import Any

TopicRef = Any
TopicName = Callable[[TopicRef], str]
EventValidator = Callable[[TopicRef, bytes, Any], bool]
EventHandler = Callable[[TopicRef, bytes, Any], Any | Awaitable[Any]]


class GraphGossipSubError(ValueError):
    """Raised when an event cannot enter the GossipSub transport."""


class LWebGraphGossipSub:
    """Bind LWeb Graph event admission to a libp2p Pubsub/GossipSub instance.

    topic_name and validate_event are mandatory so this adapter cannot silently
    invent the project's topic grammar or cryptographic event profile.
    validate_event receives the topic reference, raw event bytes, and the
    libp2p peer ID (None for a locally submitted event).
    """

    def __init__(
        self,
        pubsub: Any,
        *,
        topic_name: TopicName,
        validate_event: EventValidator,
        validate_local_event: EventValidator | None = None,
    ) -> None:
        if pubsub is None:
            raise TypeError("a started libp2p Pubsub instance is required")
        if not callable(topic_name) or not callable(validate_event):
            raise TypeError("topic_name and validate_event callbacks are required")
        self.pubsub = pubsub
        self.topic_name = topic_name
        self.validate_event = validate_event
        self.validate_local_event = validate_local_event or validate_event
        self._registered: dict[str, TopicRef] = {}
        self._subscriptions: dict[str, Any] = {}

    def _topic(self, topic_ref: TopicRef) -> str:
        value = self.topic_name(topic_ref)
        if not isinstance(value, str) or not value or len(value.encode("utf-8")) > 512:
            raise GraphGossipSubError("topic mapper returned an invalid topic name")
        return value

    def register_topic(self, topic_ref: TopicRef) -> str:
        """Install pre-forward validation and return the mapped GossipSub topic."""
        topic = self._topic(topic_ref)
        existing = self._registered.get(topic)
        if existing is not None and existing != topic_ref:
            raise GraphGossipSubError("topic mapper collision")
        if existing is None:
            def validate(peer_id: Any, message: Any) -> bool:
                topics = getattr(message, "topicIDs", ())
                if topic not in topics:
                    return False
                raw = getattr(message, "data", None)
                if not isinstance(raw, (bytes, bytearray, memoryview)):
                    return False
                try:
                    return self.validate_event(topic_ref, bytes(raw), peer_id) is True
                except Exception:
                    return False

            self.pubsub.set_topic_validator(
                topic, validate, is_async_validator=False
            )
            self._registered[topic] = topic_ref
        return topic

    async def subscribe(self, topic_ref: TopicRef) -> Any:
        """Subscribe to a topic after its admission validator has been installed."""
        topic = self.register_topic(topic_ref)
        if topic in self._subscriptions:
            return self._subscriptions[topic]
        subscription = await self.pubsub.subscribe(topic)
        self._subscriptions[topic] = subscription
        return subscription

    async def publish(self, topic_ref: TopicRef, event_bytes: bytes) -> Any:
        """Locally validate, then publish the already-encoded graph event bytes."""
        if not isinstance(event_bytes, (bytes, bytearray, memoryview)):
            raise TypeError("event_bytes must be bytes-like")
        topic = self.register_topic(topic_ref)
        raw = bytes(event_bytes)
        try:
            admitted = self.validate_local_event(topic_ref, raw, None) is True
        except Exception:
            admitted = False
        if not raw or not admitted:
            raise GraphGossipSubError("local graph event admission rejected the event")
        return await self.pubsub.publish(topic, raw)

    async def receive_one(
        self, topic_ref: TopicRef, subscription: Any, handler: EventHandler
    ) -> Any:
        """Receive one admitted message; GossipSub validates before forwarding it."""
        topic = self._topic(topic_ref)
        message = await subscription.get()
        topics = getattr(message, "topicIDs", ())
        if not isinstance(topics, (list, tuple, set)) or topic not in topics:
            raise GraphGossipSubError("GossipSub delivered a message outside the requested topic")
        raw = getattr(message, "data", None)
        if not isinstance(raw, (bytes, bytearray, memoryview)):
            raise GraphGossipSubError("GossipSub delivered a non-binary message")
        peer_id = getattr(message, "from_id", None)
        result = handler(topic_ref, bytes(raw), peer_id)
        return await result if inspect.isawaitable(result) else result

    async def unsubscribe(self, topic_ref: TopicRef) -> None:
        topic = self._topic(topic_ref)
        subscription = self._subscriptions.pop(topic, None)
        if subscription is not None:
            await self.pubsub.unsubscribe(topic)

    async def close(self) -> None:
        topics = tuple(self._subscriptions)
        for topic in topics:
            await self.pubsub.unsubscribe(topic)
        self._subscriptions.clear()
        for topic in tuple(self._registered):
            self.pubsub.remove_topic_validator(topic)
        self._registered.clear()


def create_gossipsub_router():
    """Create the py-libp2p GossipSub v1.2 router used by LWeb Graph.

    Host creation/lifecycle remains with the RP13 host supervisor so Graph does
    not become a second daemon or own a competing transport process.
    """
    try:
        from libp2p.custom_types import TProtocol
        from libp2p.pubsub.gossipsub import GossipSub
    except ImportError as exc:
        raise RuntimeError(
            "install requirements-graph.txt to enable LWeb Graph GossipSub"
        ) from exc
    return GossipSub(
        protocols=[TProtocol("/meshsub/1.2.0")],
        degree=6,
        degree_low=4,
        degree_high=12,
        time_to_live=60,
        gossip_window=3,
        gossip_history=5,
        heartbeat_initial_delay=2.0,
        heartbeat_interval=5.0,\n        min_mesh_diversity_ips=1,
        spam_protection_enabled=True,
        max_messages_per_topic_per_second=10.0,
    )
