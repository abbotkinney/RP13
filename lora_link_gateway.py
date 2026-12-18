"""Packet-transport gateway for the reliable RP13 LoRa link envelope.

This is the software gateway used by the host and by UDP-based simulations.
The exact same PeerLink envelope is used by ReliableLoRaSerialEndpoint over
USB CDC/UART; this module only supplies a datagram transport adapter.
"""
from __future__ import annotations

from time import monotonic
from typing import Callable

from lora_link import ACK, BROADCAST, PeerLink, decode


class LoRaLinkGateway:
    """Bidirectional datagram gateway with ACK, retry, and source attribution."""

    def __init__(
        self,
        node_id: int,
        on_frame: Callable[[bytes, int, tuple], None],
        *,
        retry_interval_s: float = 2.0,
        max_retries: int = 5,
        clock: Callable[[], float] = monotonic,
    ) -> None:
        if retry_interval_s <= 0 or max_retries < 0:
            raise ValueError("invalid retry policy")
        self.link = PeerLink(node_id)
        self.on_frame = on_frame
        self.retry_interval_s = float(retry_interval_s)
        self.max_retries = int(max_retries)
        self.clock = clock
        self.transport = None
        self.known_peers: dict[int, tuple] = {}
        self._sent_at: dict[tuple[int, int], float] = {}
        self._retry_count: dict[tuple[int, int], int] = {}

    def connection_made(self, transport) -> None:
        self.transport = transport

    def connection_lost(self, exc) -> None:
        self.transport = None

    def datagram_received(self, raw: bytes, address: tuple) -> None:
        packet, ack, delivered = self.link.receive(bytes(raw))
        if packet.kind == ACK:
            self.known_peers[packet.source] = address
            key = (packet.source, packet.sequence)
            self._sent_at.pop(key, None)
            self._retry_count.pop(key, None)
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
        # Remember an explicitly supplied next-hop address so timed retries
        # use the same route even before the peer has sent us a packet.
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
                continue
            address = self.known_peers.get(destination)
            if address is None:
                continue
            self.transport.sendto(raw, address)
            self._sent_at[key] = current
            self._retry_count[key] = retries + 1
            resent += 1
        return resent, tuple(expired)
