"""Transport-neutral sender and bounded receiver for Chirp Data Frame v1.

The transport supplies packet boundaries. This module knows nothing about LoRa,
USB, UDP, WebSocket, or radio configuration.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from time import monotonic
from typing import Callable, Protocol

from chirp_data_codec import (
    BROADCAST, HEADER_SIZE, MAX_PAYLOAD, ChirpDataFrame, decode, encode,
)


class PacketTransport(Protocol):
    """Minimal packet transport contract.

    max_packet_size is the complete packet size, including the CDF header.
    send_packet must send exactly one packet or raise an exception.
    """

    @property
    def max_packet_size(self) -> int: ...

    def send_packet(self, packet: bytes) -> None: ...


def send_object(
    transport: PacketTransport,
    data: bytes,
    *,
    kind: int,
    source: int,
    destination: int = BROADCAST,
    sequence: int,
    flags: int = 0,
) -> int:
    """Send one object as one or more independent CDF packets.

    No discovery or response is performed. Returns the number of packets
    handed to the transport. A transport error propagates to the caller.
    """
    data = bytes(data)
    if not data:
        raise ValueError("empty objects are not supported")
    packet_budget = int(transport.max_packet_size)
    payload_budget = min(MAX_PAYLOAD, packet_budget - HEADER_SIZE)
    if payload_budget < 1:
        raise ValueError("transport packet budget cannot fit a CDF payload")
    fragment_count = (len(data) + payload_budget - 1) // payload_budget
    if fragment_count > 0xFF:
        raise ValueError("object needs more than 255 fragments")

    sent = 0
    for index in range(fragment_count):
        start = index * payload_budget
        chunk = data[start:start + payload_budget]
        frame = ChirpDataFrame(
            kind=kind,
            flags=flags,
            source=source,
            destination=destination,
            sequence=sequence,
            fragment_index=index,
            fragment_count=fragment_count,
            payload=chunk,
        )
        transport.send_packet(encode(frame))
        sent += 1
    return sent


@dataclass
class _Assembly:
    kind: int
    flags: int
    fragment_count: int
    created_at: float
    fragments: dict[int, bytes] = field(default_factory=dict)
    size: int = 0


class FragmentAssembler:
    """Bounded, expiring, in-memory CDF fragment reassembler.

    Conflicting duplicates or metadata cause the affected assembly to be
    discarded. Identical duplicates are harmless. No ACKs are emitted.
    """

    def __init__(
        self,
        *,
        max_object_bytes: int = 64 * 1024,
        max_inflight: int = 8,
        max_fragments: int = 255,
        ttl_seconds: float = 60.0,
        clock: Callable[[], float] = monotonic,
    ) -> None:
        if max_object_bytes < 1 or max_inflight < 1:
            raise ValueError("memory limits must be positive")
        if not 1 <= max_fragments <= 255:
            raise ValueError("max_fragments must be 1..255")
        if ttl_seconds <= 0:
            raise ValueError("ttl_seconds must be positive")
        self.max_object_bytes = max_object_bytes
        self.max_inflight = max_inflight
        self.max_fragments = max_fragments
        self.ttl_seconds = ttl_seconds
        self._clock = clock
        self._assemblies: dict[tuple[int, int, int, int], _Assembly] = {}

    @property
    def inflight_count(self) -> int:
        self.expire()
        return len(self._assemblies)

    def expire(self) -> int:
        """Discard expired partial objects and return the number removed."""
        now = self._clock()
        expired = [
            key for key, item in self._assemblies.items()
            if now - item.created_at >= self.ttl_seconds
        ]
        for key in expired:
            del self._assemblies[key]
        return len(expired)

    def ingest(self, packet: bytes) -> bytes | None:
        """Consume one CDF packet; return completed object bytes or None."""
        frame = decode(packet)
        if frame.fragment_count > self.max_fragments:
            raise ValueError("fragment count exceeds receiver policy")
        if frame.fragment_count == 1:
            if len(frame.payload) > self.max_object_bytes:
                raise ValueError("object exceeds receiver size limit")
            return frame.payload

        self.expire()
        key = (frame.source, frame.destination, frame.sequence, frame.kind)
        assembly = self._assemblies.get(key)

        if assembly is None:
            if len(self._assemblies) >= self.max_inflight:
                raise BufferError("too many incomplete objects")
            assembly = _Assembly(
                kind=frame.kind,
                flags=frame.flags,
                fragment_count=frame.fragment_count,
                created_at=self._clock(),
            )
            self._assemblies[key] = assembly
        elif (assembly.flags != frame.flags or
              assembly.fragment_count != frame.fragment_count):
            del self._assemblies[key]
            raise ValueError("fragment metadata conflict; assembly discarded")

        existing = assembly.fragments.get(frame.fragment_index)
        if existing is not None:
            if existing == frame.payload:
                return None
            del self._assemblies[key]
            raise ValueError("conflicting duplicate fragment; assembly discarded")

        if assembly.size + len(frame.payload) > self.max_object_bytes:
            del self._assemblies[key]
            raise ValueError("reassembled object exceeds receiver size limit")

        assembly.fragments[frame.fragment_index] = frame.payload
        assembly.size += len(frame.payload)

        if len(assembly.fragments) != assembly.fragment_count:
            return None

        result = b"".join(
            assembly.fragments[index] for index in range(assembly.fragment_count)
        )
        del self._assemblies[key]
        return result
