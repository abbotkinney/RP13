"""Source-attributed reliable LoRa link envelope for RP13.

The link envelope is deliberately separate from the 13-byte RP13 base frame and its 14-byte MNP wrapper.
It adds endpoint IDs, sequence numbers, CRC-16, stop-and-wait ACK/retry state,
and duplicate suppression. Physical radio I/O is supplied by an adapter.
"""
from __future__ import annotations

from dataclasses import dataclass

import rp13_codec

MAGIC = b"RL"
VERSION = 1
DATA = 1
ACK = 2
FRAME_LEN = rp13_codec.FRAME_SIZE
MNP_FRAME_LEN = rp13_codec.MNP_FRAME_SIZE
BASE_DATA_LEN = 11 + FRAME_LEN + 2
DATA_LEN = 11 + MNP_FRAME_LEN + 2
ACK_LEN = 13
BROADCAST = 0xFFFF
MAX_NODE_ID = 0xFFFE


def crc16(data: bytes) -> int:
    """CRC-16/CCITT-FALSE (poly 0x1021, init 0xFFFF, no reflection/xorout)."""
    crc = 0xFFFF
    for byte in data:
        crc ^= byte << 8
        for _ in range(8):
            crc = ((crc << 1) ^ 0x1021) & 0xFFFF if crc & 0x8000 else (crc << 1) & 0xFFFF
    return crc


def _header(kind: int, source: int, destination: int, sequence: int, payload: bytes) -> bytes:
    if kind not in (DATA, ACK):
        raise ValueError("unknown LoRa link packet type")
    if not 1 <= source <= MAX_NODE_ID:
        raise ValueError("source must be a unicast node ID")
    if not 1 <= destination <= MAX_NODE_ID and destination != BROADCAST:
        raise ValueError("destination must be unicast or broadcast")
    if not 0 <= sequence <= 0xFFFF:
        raise ValueError("sequence must fit uint16")
    if kind == DATA and len(payload) not in (FRAME_LEN, MNP_FRAME_LEN):
        raise ValueError("DATA must carry one 13-byte RP13 or 14-byte RP13+MNP packet")
    if kind == ACK and payload:
        raise ValueError("ACK must not carry a payload")
    return (MAGIC + bytes((VERSION, kind)) + source.to_bytes(2, "big")
            + destination.to_bytes(2, "big") + sequence.to_bytes(2, "big")
            + bytes((len(payload),)) + payload)


@dataclass(frozen=True)
class Packet:
    kind: int
    source: int
    destination: int
    sequence: int
    payload: bytes


def encode_data(source: int, destination: int, sequence: int, frame: bytes) -> bytes:
    frame = bytes(frame)
    decoded = (rp13_codec.decode_mnp(frame, strict=False) if len(frame) == MNP_FRAME_LEN
               else rp13_codec.decode(frame, strict=False))
    if decoded is None:
        raise ValueError("DATA payload must be one valid RP13 or RP13+MNP packet")
    body = _header(DATA, source, destination, sequence, frame)
    return body + crc16(body).to_bytes(2, "big")


def encode_ack(source: int, destination: int, sequence: int) -> bytes:
    body = _header(ACK, source, destination, sequence, b"")
    return body + crc16(body).to_bytes(2, "big")


def decode(packet: bytes) -> Packet:
    if not isinstance(packet, bytes) or len(packet) not in (BASE_DATA_LEN, DATA_LEN, ACK_LEN):
        raise ValueError("invalid LoRa link packet length")
    if packet[:2] != MAGIC or packet[2] != VERSION:
        raise ValueError("invalid LoRa link magic/version")
    kind, source = packet[3], int.from_bytes(packet[4:6], "big")
    destination = int.from_bytes(packet[6:8], "big")
    sequence = int.from_bytes(packet[8:10], "big")
    length = packet[10]
    if len(packet) != 11 + length + 2:
        raise ValueError("invalid LoRa link payload length")
    if crc16(packet[:-2]) != int.from_bytes(packet[-2:], "big"):
        raise ValueError("LoRa link CRC mismatch")
    if kind == DATA and length not in (FRAME_LEN, MNP_FRAME_LEN):
        raise ValueError("invalid DATA payload length")
    if kind == ACK and length != 0:
        raise ValueError("invalid ACK payload length")
    if kind not in (DATA, ACK) or not 1 <= source <= MAX_NODE_ID:
        raise ValueError("invalid LoRa link endpoint")
    if not (1 <= destination <= MAX_NODE_ID or destination == BROADCAST):
        raise ValueError("invalid LoRa link destination")
    payload = packet[11:-2]
    if kind == DATA:
        decoded = (rp13_codec.decode_mnp(payload, strict=False) if len(payload) == MNP_FRAME_LEN
                   else rp13_codec.decode(payload, strict=False))
        if decoded is None:
            raise ValueError("invalid inner RP13 frame")
    return Packet(kind, source, destination, sequence, payload)


class PeerLink:
    """Stop-and-wait endpoint with per-peer duplicate suppression and ACK matching."""

    def __init__(self, node_id: int):
        if not 1 <= node_id <= MAX_NODE_ID:
            raise ValueError("node_id must be 1..65534")
        self.node_id = node_id
        self._next_sequence = 0
        self._last_received: dict[int, int] = {}
        self._pending: dict[tuple[int, int], bytes] = {}

    def send(self, destination: int, frame: bytes) -> bytes:
        if destination != BROADCAST and any(peer == destination for peer, _ in self._pending):
            raise RuntimeError("stop-and-wait: destination already has an unacknowledged packet")
        sequence = self._next_sequence
        raw = encode_data(self.node_id, destination, sequence, bytes(frame))
        self._next_sequence = (sequence + 1) & 0xFFFF
        if destination != BROADCAST:
            self._pending[(destination, sequence)] = raw
        return raw

    def pending_packets(self) -> tuple[tuple[int, int, bytes], ...]:
        return tuple((peer, seq, raw) for (peer, seq), raw in sorted(self._pending.items()))

    def retransmit(self, destination: int, sequence: int) -> bytes:
        try:
            return self._pending[(destination, sequence)]
        except KeyError as exc:
            raise KeyError("no matching unacknowledged packet") from exc

    def cancel_pending(self, destination: int, sequence: int) -> bool:
        return self._pending.pop((destination, sequence), None) is not None

    def acknowledge(self, raw: bytes) -> bool:
        packet = decode(raw)
        if packet.kind != ACK or packet.destination != self.node_id:
            return False
        return self.cancel_pending(packet.source, packet.sequence)

    def receive(self, raw: bytes) -> tuple[Packet, bytes | None, bool]:
        packet = decode(raw)
        if packet.destination not in (self.node_id, BROADCAST):
            raise ValueError("packet addressed to another node")
        if packet.kind == ACK:
            self.acknowledge(raw)
            return packet, None, False

        previous = self._last_received.get(packet.source)
        delta = None if previous is None else (packet.sequence - previous) & 0xFFFF
        # Stop-and-wait accepts only the next forward sequence. Equal and old
        # packets are duplicates; modulo arithmetic handles uint16 wraparound.
        duplicate = delta is not None and (delta == 0 or delta >= 0x8000)
        ack = None if packet.destination == BROADCAST else encode_ack(
            self.node_id, packet.source, packet.sequence
        )
        if not duplicate:
            self._last_received[packet.source] = packet.sequence
        return packet, ack, not duplicate
