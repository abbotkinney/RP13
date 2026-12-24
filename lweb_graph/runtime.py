"""In-process LWeb Graph runtime, owned by the RP13 host.

The runtime deliberately accepts an injected event validator and optional
GossipSub adapter. It does not invent publisher cryptography, topic grammar,
or a second peer/topology database.
"""
from __future__ import annotations

import asyncio
import base64
import hashlib
import json
import time
import uuid
from collections import defaultdict, deque
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Callable

from .topology import LWebGraphTopologyProjection


@dataclass(frozen=True)
class GraphEvent:
    topic: tuple[str, str]
    kind: str
    payload: bytes
    content_type: str
    created_at: str
    expires_at: str | None
    publisher_pid: str
    proof: dict[str, str]
    digest: str
    sequence: int = 0


@dataclass(frozen=True)
class GraphDelivery:
    phase: str
    event: GraphEvent | None = None
    cursor: str | None = None
    detail: str | None = None


@dataclass
class _Subscription:
    topic: tuple[str, str]
    queue: asyncio.Queue
    deadline: float
    kinds: frozenset[str] | None
    replay: deque[GraphEvent]
    history_complete_pending: bool
    history_cursor: str | None
    history_partial: bool
    closed: bool = False


class GraphAdmissionError(ValueError):
    pass


class LWebGraphRuntime:
    """Bounded event history and live subscriptions over the host's map runtime.

    Publisher proof verification is fail-closed: callers must supply a verifier.
    The optional transport is an already-started LWebGraphGossipSub adapter
    owned by the host supervisor.
    """

    def __init__(
        self,
        map_runtime: Any,
        *,
        validate_event: Callable[[dict[str, Any], bytes, Any], bool] | None = None,
        transport: Any = None,
        history_limit: int = 10000,
        dedup_limit: int = 50000,
        event_ttl_seconds: int = 86400,
        subscription_ttl_seconds: int = 3600,
    ) -> None:
        if history_limit < 1 or dedup_limit < 1 or event_ttl_seconds < 1 or subscription_ttl_seconds < 1:
            raise ValueError("graph limits must be positive")
        self.topology = LWebGraphTopologyProjection(map_runtime)
        self.map_runtime = map_runtime
        self.validate_event = validate_event
        self.transport = transport
        self.history_limit = history_limit
        self.dedup_limit = dedup_limit
        self.event_ttl_seconds = event_ttl_seconds
        self.subscription_ttl_seconds = subscription_ttl_seconds
        self._history: dict[tuple[str, str], deque[GraphEvent]] = defaultdict(
            lambda: deque(maxlen=self.history_limit)
        )
        self._seen: dict[str, float] = {}
        self._sequence: dict[tuple[str, str], int] = defaultdict(int)
        self._subscriptions: dict[str, _Subscription] = {}
        self._lock = asyncio.Lock()

    @staticmethod
    def _topic(topic: dict[str, Any]) -> tuple[str, str]:
        if not isinstance(topic, dict):
            raise GraphAdmissionError("topic must be an object")
        namespace, name = topic.get("namespace"), topic.get("name")
        if not all(isinstance(v, str) and v and len(v.encode("utf-8")) <= 256
                   for v in (namespace, name)):
            raise GraphAdmissionError("invalid topic namespace or name")
        return namespace, name

    @staticmethod
    def _timestamp(value: str | None, field: str) -> str | None:
        if value is None:
            return None
        if not isinstance(value, str):
            raise GraphAdmissionError(f"{field} must be RFC3339 text")
        try:
            parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
        except ValueError as exc:
            raise GraphAdmissionError(f"invalid {field}") from exc
        if parsed.tzinfo is None:
            raise GraphAdmissionError(f"{field} must include a timezone")
        return parsed.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")

    @staticmethod
    def _cursor(index: int, topic: tuple[str, str]) -> str:
        payload = json.dumps(
            {"topic": [topic[0], topic[1]], "sequence": index},
            separators=(",", ":"), ensure_ascii=False,
        ).encode("utf-8")
        return base64.urlsafe_b64encode(payload).decode("ascii").rstrip("=")

    @staticmethod
    def _cursor_index(cursor: str | None, topic: tuple[str, str]) -> int:
        if cursor is None:
            return 0
        try:
            raw = base64.urlsafe_b64decode(cursor + "=" * (-len(cursor) % 4))
            value = json.loads(raw.decode("utf-8"))
            if value.get("topic") != [topic[0], topic[1]]:
                raise ValueError
            sequence = value.get("sequence")
            if isinstance(sequence, bool) or not isinstance(sequence, int) or sequence < 0:
                raise ValueError
            return sequence
        except (ValueError, UnicodeError, AttributeError, TypeError):
            raise GraphAdmissionError("invalid graph cursor") from None

    def topology_snapshot(self, *, include_expired: bool = False) -> dict[str, Any]:
        return self.topology.snapshot(include_expired=include_expired)

    def discover(self, *, limit: int = 100) -> dict[str, Any]:
        if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= 500:
            raise GraphAdmissionError("discovery limit must be between 1 and 500")
        snapshot = self.topology_snapshot()
        # Map topology references are not authenticated libp2p peer IDs.
        # Keep the node references explicit and leave peer IDs unset until an
        # independently authenticated transport-to-node binding exists.
        peers = [{
            "nodeRef": node["nodeRef"],
            "peerId": None,
            "transports": node["transports"],
            "capabilities": [],
            "reachability": [{
                "targetNodeRef": link["toNodeRef"],
                "targetPeerId": None,
                "direction": link["direction"],
                "transport": link["transport"],
                "observedAt": link["observedAt"],
                "expiresAt": link["expiresAt"],
            } for link in snapshot["links"] if link["fromNodeRef"] == node["nodeRef"]],
            "lastSeen": node["lastSeen"],
            "verification": node["verification"],
            "authorization": node["authorization"],
        } for node in snapshot["nodes"]]
        return {"peers": peers[:limit], "complete": snapshot["complete"],
                "partialReasons": snapshot["partialReasons"]}

    def _expire_subscriptions_locked(self, now: float) -> None:
        expired = [sid for sid, sub in self._subscriptions.items() if sub.deadline <= now]
        for sid in expired:
            sub = self._subscriptions.pop(sid)
            while not sub.queue.empty():
                try:
                    sub.queue.get_nowait()
                except asyncio.QueueEmpty:
                    break
            sub.queue.put_nowait(GraphDelivery("CLOSED", detail="subscription lease expired"))
            sub.closed = True

    async def publish(self, event: dict[str, Any], *, peer_id: Any = None) -> dict[str, Any]:
        return await self._publish(event, peer_id=peer_id,
                                   validator=self.validate_event, propagate=True)

    async def publish_remote(self, event: dict[str, Any], *, peer_id: Any,
                             validator: Callable[[dict[str, Any], bytes, Any], bool]) -> dict[str, Any]:
        """Admit a peer-delivered event without rebroadcasting it."""
        if peer_id is None or not callable(validator):
            raise GraphAdmissionError("remote publication requires an authenticated peer and validator")
        return await self._publish(event, peer_id=peer_id,
                                   validator=validator, propagate=False)

    async def _publish(self, event: dict[str, Any], *, peer_id: Any,
                       validator: Callable[[dict[str, Any], bytes, Any], bool] | None,
                       propagate: bool) -> dict[str, Any]:
        if not isinstance(event, dict):
            raise GraphAdmissionError("event must be an object")
        if validator is None:
            raise GraphAdmissionError("no approved publisher-proof verifier configured")
        topic = self._topic(event.get("topic"))
        payload = event.get("payload")
        if not isinstance(payload, (bytes, bytearray, memoryview)):
            raise GraphAdmissionError("payload must be bytes")
        raw = bytes(payload)
        if not raw or len(raw) > 1_048_576:
            raise GraphAdmissionError("payload size is outside the permitted range")
        kind, content_type = event.get("kind"), event.get("contentType")
        publisher = event.get("publisherPid")
        proof = event.get("proof")
        if not isinstance(kind, str) or not kind or not isinstance(content_type, str) or not content_type:
            raise GraphAdmissionError("kind and contentType are required")
        if not isinstance(publisher, str) or not publisher or not isinstance(proof, dict):
            raise GraphAdmissionError("publisher identity and proof references are required")
        created = self._timestamp(event.get("createdAt"), "createdAt")
        if created is None:
            raise GraphAdmissionError("createdAt is required")
        required_proof = ("participantPid", "credentialRef", "proofRef", "proofProfile")
        if any(not isinstance(proof.get(key), str) or not proof.get(key) for key in required_proof):
            raise GraphAdmissionError("all publisher proof references are required")
        expires = self._timestamp(event.get("expiresAt"), "expiresAt")
        if expires and datetime.fromisoformat(expires.replace("Z", "+00:00")) <= datetime.now(timezone.utc):
            raise GraphAdmissionError("event is expired")
        normalized = dict(event)
        normalized["topic"] = {"namespace": topic[0], "name": topic[1]}
        try:
            admitted = validator(normalized, raw, peer_id) is True
        except Exception:
            admitted = False
        if not admitted:
            raise GraphAdmissionError("publisher proof or topic policy rejected the event")
        proof_view = {key: str(proof[key]) for key in
                      ("participantPid", "credentialRef", "proofRef", "proofProfile")
                      if key in proof}
        canonical_event = json.dumps(
            {
                "topic": [topic[0], topic[1]],
                "kind": kind,
                "payload": base64.urlsafe_b64encode(raw).decode("ascii").rstrip("="),
                "contentType": content_type,
                "createdAt": created,
                "expiresAt": expires,
                "publisherPid": publisher,
                "proof": {key: proof_view[key] for key in
                          ("participantPid", "credentialRef", "proofProfile")},
                "eventSignature": event.get("eventSignature"),
            },
            sort_keys=True,
            separators=(",", ":"),
            ensure_ascii=False,
        ).encode("utf-8")
        digest = hashlib.sha256(canonical_event).hexdigest()
        wire_envelope = None
        topic_ref = {"namespace": topic[0], "name": topic[1]}
        if propagate and self.transport is not None:
            publisher_proof = event.get("publisherProof")
            event_signature = event.get("eventSignature")
            if not isinstance(publisher_proof, dict) or not isinstance(event_signature, str):
                raise GraphAdmissionError("federated publication requires inline proof and participant event signature")
            wire_event = {
                "topic": topic_ref,
                "kind": kind,
                "payload": base64.urlsafe_b64encode(raw).decode("ascii").rstrip("="),
                "contentType": content_type,
                "createdAt": created,
                "expiresAt": expires,
                "publisherPid": publisher,
                "proof": proof_view,
                "eventSignature": event_signature,
            }
            wire_envelope = json.dumps(
                {"version": 1, "event": wire_event, "publisherProof": publisher_proof},
                sort_keys=True, separators=(",", ":"), ensure_ascii=False,
            ).encode("utf-8")
            validate_local = getattr(self.transport, "validate_local", None)
            if not callable(validate_local) or validate_local(topic_ref, wire_envelope) is not True:
                raise GraphAdmissionError("participant event signature or federation envelope rejected")
        now = time.monotonic()
        async with self._lock:
            self._expire_subscriptions_locked(now)
            self._seen = {key: expiry for key, expiry in self._seen.items() if expiry > now}
            if digest in self._seen:
                return {"status": "ACCEPTED_LOCAL", "peerReceiptCount": 0, "duplicate": True}
            self._seen[digest] = now + self.event_ttl_seconds
            while len(self._seen) > self.dedup_limit:
                self._seen.pop(next(iter(self._seen)))
            stored = GraphEvent(topic, kind, raw, content_type, created, expires,
                                publisher, proof_view, digest)
            history = self._history[topic]
            self._sequence[topic] += 1
            stored = GraphEvent(
                stored.topic, stored.kind, stored.payload, stored.content_type,
                stored.created_at, stored.expires_at, stored.publisher_pid,
                stored.proof, stored.digest, self._sequence[topic],
            )
            history.append(stored)
            cursor = self._cursor(stored.sequence, topic)
            for sub in tuple(self._subscriptions.values()):
                if sub.topic != topic or sub.closed:
                    continue
                if sub.kinds is not None and stored.kind not in sub.kinds:
                    continue
                if sub.queue.full():
                    while not sub.queue.empty():
                        try:
                            sub.queue.get_nowait()
                        except asyncio.QueueEmpty:
                            break
                    sub.queue.put_nowait(GraphDelivery(
                        "CLOSED", cursor=cursor,
                        detail="live queue overflow; resume with graphQuery or a new history subscription",
                    ))
                    sub.closed = True
                else:
                    sub.queue.put_nowait(GraphDelivery("LIVE", stored, cursor))
        if wire_envelope is not None:
            await self.transport.publish(topic_ref, wire_envelope)
        return {"status": "ACCEPTED_LOCAL", "peerReceiptCount": 0,
                "duplicate": False, "cursor": cursor}

    async def query(self, topic: dict[str, Any], *, after: str | None = None,
                    limit: int = 100, kinds: list[str] | None = None) -> dict[str, Any]:
        key = self._topic(topic)
        if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= 500:
            raise GraphAdmissionError("query limit must be between 1 and 500")
        offset = self._cursor_index(after, key)
        async with self._lock:
            events = list(self._history.get(key, ()))
        first_sequence = events[0].sequence if events else 1
        history_complete = not events or offset >= first_sequence - 1
        eligible = [item for item in events if item.sequence > offset]
        if kinds:
            eligible = [item for item in eligible if item.kind in kinds]
        page = eligible[:limit]
        next_cursor = self._cursor(page[-1].sequence, key) if len(eligible) > len(page) and page else None
        partial_reasons = [] if history_complete else ["cursor-precedes-retained-history"]
        return {"events": page, "nextCursor": next_cursor,
                "historyComplete": history_complete, "partialReasons": partial_reasons}

    async def open_subscription(
        self,
        topic: dict[str, Any],
        *,
        queue_size: int = 256,
        history: bool = False,
        after: str | None = None,
        kinds: list[str] | None = None,
    ) -> str:
        key = self._topic(topic)
        if isinstance(queue_size, bool) or not isinstance(queue_size, int) or not 1 <= queue_size <= 4096:
            raise GraphAdmissionError("invalid subscription queue size")
        if after is not None and not history:
            raise GraphAdmissionError("an after cursor requires history=AVAILABLE")
        offset = self._cursor_index(after, key) if after is not None else 0
        if kinds is not None and (not isinstance(kinds, list) or any(not isinstance(k, str) or not k for k in kinds)):
            raise GraphAdmissionError("subscription kinds must be non-empty strings")
        subscription_id = str(uuid.uuid4())
        async with self._lock:
            now = time.monotonic()
            self._expire_subscriptions_locked(now)
            retained = list(self._history.get(key, ()))
            latest_sequence = self._sequence.get(key, 0)
            if offset > latest_sequence:
                raise GraphAdmissionError("subscription cursor is ahead of the topic history")
            first_sequence = retained[0].sequence if retained else latest_sequence + 1
            partial = offset < first_sequence - 1
            replay = deque(
                event for event in retained
                if event.sequence > offset and (kinds is None or event.kind in kinds)
            ) if history else deque()
            self._subscriptions[subscription_id] = _Subscription(
                topic=key,
                queue=asyncio.Queue(maxsize=queue_size),
                deadline=now + self.subscription_ttl_seconds,
                kinds=frozenset(kinds) if kinds else None,
                replay=replay,
                history_complete_pending=history,
                history_cursor=self._cursor(latest_sequence, key) if latest_sequence else None,
                history_partial=partial,
            )
        return subscription_id

    async def replay_subscription(self, subscription_id: str, *, after: str | None = None) -> None:
        """Atomically replace a subscription's pending history with a cursor replay."""
        async with self._lock:
            sub = self._subscriptions.get(subscription_id)
            if sub is None or sub.closed:
                raise GraphAdmissionError("unknown, expired, or closed subscription")
            offset = self._cursor_index(after, sub.topic) if after is not None else 0
            retained = list(self._history.get(sub.topic, ()))
            latest_sequence = self._sequence.get(sub.topic, 0)
            if offset > latest_sequence:
                raise GraphAdmissionError("subscription cursor is ahead of the topic history")
            first_sequence = retained[0].sequence if retained else latest_sequence + 1
            sub.history_partial = offset < first_sequence - 1
            sub.replay = deque(
                event for event in retained
                if event.sequence > offset and (sub.kinds is None or event.kind in sub.kinds)
            )
            sub.history_complete_pending = True
            sub.history_cursor = self._cursor(latest_sequence, sub.topic) if latest_sequence else None
            # The replay snapshot now includes every event already queued as
            # live. Clear that queue under the same lock; later commits are live.
            while not sub.queue.empty():
                try:
                    sub.queue.get_nowait()
                except asyncio.QueueEmpty:
                    break

    async def subscription_initial_cursor(self, subscription_id: str) -> str | None:
        async with self._lock:
            sub = self._subscriptions.get(subscription_id)
            return sub.history_cursor if sub is not None else None

    async def next_delivery(self, subscription_id: str, *, timeout: float | None = None) -> GraphDelivery:
        async with self._lock:
            now = time.monotonic()
            self._expire_subscriptions_locked(now)
            sub = self._subscriptions.get(subscription_id)
            if sub is None:
                return GraphDelivery("CLOSED", detail="unknown, expired, or closed subscription")
            if sub.replay:
                event = sub.replay.popleft()
                return GraphDelivery("HISTORY", event, self._cursor(event.sequence, sub.topic))
            if sub.history_complete_pending:
                sub.history_complete_pending = False
                detail = "partial:cursor-precedes-retained-history" if sub.history_partial else None
                return GraphDelivery("HISTORY_COMPLETE", cursor=sub.history_cursor, detail=detail)
            if sub.closed and sub.queue.empty():
                return GraphDelivery("CLOSED", detail="subscription closed")
            queue, deadline = sub.queue, sub.deadline
            remaining = max(0.0, deadline - now)
        wait_for = remaining if timeout is None else min(timeout, remaining)
        try:
            return await asyncio.wait_for(queue.get(), wait_for)
        except asyncio.TimeoutError:
            if remaining <= wait_for:
                async with self._lock:
                    self._expire_subscriptions_locked(time.monotonic())
                try:
                    return queue.get_nowait()
                except asyncio.QueueEmpty:
                    return GraphDelivery("CLOSED", detail="subscription lease expired")
            raise

    async def close_subscription(self, subscription_id: str) -> bool:
        async with self._lock:
            entry = self._subscriptions.pop(subscription_id, None)
            if entry is None:
                return True
            sub = entry
            sub.replay.clear()
            sub.history_complete_pending = False
            while not sub.queue.empty():
                try:
                    sub.queue.get_nowait()
                except asyncio.QueueEmpty:
                    break
            sub.queue.put_nowait(GraphDelivery("CLOSED"))
            sub.closed = True
            return True

    async def close(self) -> None:
        async with self._lock:
            for sub in self._subscriptions.values():
                sub.replay.clear()
                sub.history_complete_pending = False
                while not sub.queue.empty():
                    try:
                        sub.queue.get_nowait()
                    except asyncio.QueueEmpty:
                        break
                sub.queue.put_nowait(GraphDelivery("CLOSED"))
                sub.closed = True
            self._subscriptions.clear()
        if self.transport is not None:
            await self.transport.close()
