"""Reliable LoRa link endpoint over the repository's binary serial framing.

The serial wire record is uint16-big-endian packet_length followed by one RL
link packet. DATA carries exactly one unchanged 13-byte RP13 frame. This module
is fully testable with ordinary byte streams; it does not require an SX1262,
RadioLib, pyserial, or a physical PHY.
"""
from __future__ import annotations

from dataclasses import dataclass
from time import monotonic
from typing import BinaryIO, Callable

from chirp_data_serial import SerialPacketTransport
from lora_link import ACK, BROADCAST, PeerLink, decode


@dataclass(frozen=True)
class ReceivedFrame:
    source: int
    destination: int
    sequence: int
    frame: bytes


@dataclass(frozen=True)
class RetryResult:
    retransmitted: int
    expired: tuple[tuple[int, int], ...]


class ReliableLoRaSerialEndpoint:
    """One reliable endpoint bound to a binary serial byte stream.

    Stop-and-wait is enforced independently per destination. ACKs are emitted
    immediately after valid DATA receipt, including duplicates; duplicate DATA
    is never delivered to the RP13 engine twice. Retries resend the exact same
    envelope bytes and sequence number.
    """

    def __init__(
        self,
        stream: BinaryIO,
        node_id: int,
        *,
        max_packet_size: int = 255,
        retry_interval_s: float = 2.0,
        max_retries: int = 5,
        clock: Callable[[], float] = monotonic,
    ) -> None:
        if retry_interval_s <= 0:
            raise ValueError("retry_interval_s must be positive")
        if max_retries < 0:
            raise ValueError("max_retries cannot be negative")
        self.transport = SerialPacketTransport(stream, max_packet_size=max_packet_size)
        self.link = PeerLink(node_id)
        self.retry_interval_s = float(retry_interval_s)
        self.max_retries = int(max_retries)
        self.clock = clock
        self._sent_at: dict[tuple[int, int], float] = {}
        self._retry_count: dict[tuple[int, int], int] = {}

    @property
    def node_id(self) -> int:
        return self.link.node_id

    @property
    def pending(self) -> tuple[tuple[int, int], ...]:
        return tuple((peer, seq) for peer, seq, _ in self.link.pending_packets())

    def send_frame(self, destination: int, rp13_frame: bytes) -> int:
        raw = self.link.send(destination, rp13_frame)
        packet = decode(raw)
        self.transport.send_packet(raw)
        if destination != BROADCAST:
            key = (destination, packet.sequence)
            self._sent_at[key] = self.clock()
            self._retry_count[key] = 0
        return packet.sequence

    def receive_frame(self) -> ReceivedFrame | None:
        """Read one complete serial record, ACK DATA, and return new RP13 data."""
        raw = self.transport.receive_packet()
        packet, ack, delivered = self.link.receive(raw)
        if packet.kind == ACK:
            key = (packet.source, packet.sequence)
            self._sent_at.pop(key, None)
            self._retry_count.pop(key, None)
            return None
        if ack is not None:
            self.transport.send_packet(ack)
        if not delivered:
            return None
        return ReceivedFrame(
            source=packet.source,
            destination=packet.destination,
            sequence=packet.sequence,
            frame=packet.payload,
        )

    def retry_due(self, *, now: float | None = None) -> RetryResult:
        """Retransmit due packets or expire them after the configured retry cap."""
        current = self.clock() if now is None else float(now)
        retransmitted = 0
        expired: list[tuple[int, int]] = []
        for destination, sequence, raw in self.link.pending_packets():
            key = (destination, sequence)
            sent_at = self._sent_at.get(key, current)
            if current - sent_at < self.retry_interval_s:
                continue
            retries = self._retry_count.get(key, 0)
            if retries >= self.max_retries:
                self.link.cancel_pending(destination, sequence)
                self._sent_at.pop(key, None)
                self._retry_count.pop(key, None)
                expired.append(key)
                continue
            self.transport.send_packet(raw)
            self._sent_at[key] = current
            self._retry_count[key] = retries + 1
            retransmitted += 1
        return RetryResult(retransmitted, tuple(expired))
