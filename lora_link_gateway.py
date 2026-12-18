"""Packet-transport gateway for the reliable RP13 LoRa link envelope.

The host-facing queue serializes bursts through the link's stop-and-wait ACK
window. A fax sender may enqueue all rows at once; only one frame per peer is
on air until its matching ACK arrives. Queues are bounded.
"""
from __future__ import annotations

from collections import deque
from time import monotonic
from typing import Callable

from lora_link import ACK, BROADCAST, PeerLink, decode


class LoRaLinkGateway:
    """Bidirectional datagram gateway with bounded per-peer FIFO and ACK/retry."""

    def __init__(
        self,
        node_id: int,
        on_frame: Callable[[bytes, int, tuple], None],
        *,
        retry_interval_s: float = 2.0,
        max_retries: int = 5,
        max_queued_frames: int = 256,
        clock: Callable[[], float] = monotonic,
        on_ack: Callable[[int, int, int], None] | None = None,
        on_failure: Callable[[int, int, int], None] | None = None,
    ) -> None:
        if retry_interval_s <= 0 or max_retries < 0 or max_queued_frames < 1:
            raise ValueError("invalid retry or queue policy")
        self.link = PeerLink(node_id)
        self.on_frame = on_frame
        self.on_ack = on_ack
        self.on_failure = on_failure
        self.retry_interval_s = float(retry_interval_s)
        self.max_retries = int(max_retries)
        self.max_queued_frames = int(max_queued_frames)
        self.clock = clock
        self.transport = None
        self.known_peers: dict[int, tuple] = {}
        self._sent_at: dict[tuple[int, int], float] = {}
        self._retry_count: dict[tuple[int, int], int] = {}
        self._queues: dict[int, deque[bytes]] = {}

    def connection_made(self, transport) -> None:
        self.transport = transport

    def connection_lost(self, exc) -> None:
        self.transport = None

    def _has_pending(self, destination: int) -> bool:
        return any(peer == destination for peer, _sequence, _raw in self.link.pending_packets())

    def queue_depth(self, destination: int) -> int:
        queued = len(self._queues.get(destination, ()))
        return queued + int(self._has_pending(destination))

    def queue_frame(self, destination: int, frame: bytes, *, address: tuple | None = None) -> int:
        """Queue one frame and start transmission if this peer's ACK window is free."""
        if self.transport is None:
            raise RuntimeError("LoRa link datagram transport is not connected")
        if destination == BROADCAST:
            self.send_frame(destination, frame, address=address)
            return 0
        target = address or self.known_peers.get(destination)
        if target is None:
            raise KeyError(f"no address is known for LoRa peer {destination}")
        self.known_peers[destination] = target
        queue = self._queues.setdefault(destination, deque())
        if len(queue) >= self.max_queued_frames:
            raise BufferError(f"LoRa peer {destination} transmit queue is full")
        queue.append(bytes(frame))
        self._pump(destination)
        return self.queue_depth(destination)

    def _pump(self, destination: int) -> None:
        if self.transport is None or self._has_pending(destination):
            return
        queue = self._queues.get(destination)
        if not queue:
            self._queues.pop(destination, None)
            return
        frame = queue.popleft()
        if not queue:
            self._queues.pop(destination, None)
        self.send_frame(destination, frame)

    def datagram_received(self, raw: bytes, address: tuple) -> None:
        packet, ack, delivered = self.link.receive(bytes(raw))
        if packet.kind == ACK:
            self.known_peers[packet.source] = address
            key = (packet.source, packet.sequence)
            self._sent_at.pop(key, None)
            self._retry_count.pop(key, None)
            self._pump(packet.source)
            if self.on_ack is not None:
                self.on_ack(packet.source, packet.sequence, self.queue_depth(packet.source))
            return
        self.known_peers[packet.source] = address
        if ack is not None:
            self.transport.sendto(ack, address)
        if delivered:
            self.on_frame(packet.payload, packet.source, address)

    def send_frame(self, destination: int, frame: bytes, *, address: tuple | None = None) -> int:
        if self.transport is None:
            raise RuntimeError("LoRa link datagram transport is not connected")
        if destination == BROADCAST:
            targets = [address] if address is not None else list(dict.fromkeys(self.known_peers.values()))
            if not targets:
                raise RuntimeError("no known peers for LoRa broadcast")
            raw = self.link.send(BROADCAST, frame)
            for target in targets:
                self.transport.sendto(raw, target)
            return decode(raw).sequence
        target = address or self.known_peers.get(destination)
        if target is None:
            raise KeyError(f"no address is known for LoRa peer {destination}")
        self.known_peers[destination] = target
        raw = self.link.send(destination, frame)
        packet = decode(raw)
        self.transport.sendto(raw, target)
        key = (destination, packet.sequence)
        self._sent_at[key] = self.clock()
        self._retry_count[key] = 0
        return packet.sequence

    def retry_due(self, *, now: float | None = None) -> tuple[int, tuple[tuple[int, int], ...]]:
        if self.transport is None:
            return 0, ()
        current = self.clock() if now is None else float(now)
        resent = 0
        expired = []
        for destination, sequence, raw in self.link.pending_packets():
            key = (destination, sequence)
            if current - self._sent_at.get(key, current) < self.retry_interval_s:
                continue
            retries = self._retry_count.get(key, 0)
            if retries >= self.max_retries:
                self.link.cancel_pending(destination, sequence)
                self._sent_at.pop(key, None)
                self._retry_count.pop(key, None)
                expired.append(key)
                if self.on_failure is not None:
                    self.on_failure(destination, sequence, self.queue_depth(destination))
                self._pump(destination)
                continue
            address = self.known_peers.get(destination)
            if address is None:
                continue
            self.transport.sendto(raw, address)
            self._sent_at[key] = current
            self._retry_count[key] = retries + 1
            resent += 1
        return resent, tuple(expired)
