"""Experimental Woz-style LWEB transforms; not canonical RP-13 frames."""
from __future__ import annotations
from dataclasses import dataclass
import struct

FRAME_BYTES = 13
GRID_HEIGHT = 40
VISUAL_BITS = 40
VISUAL_MASK = (1 << VISUAL_BITS) - 1

class PreCompoundError(ValueError):
    pass

class PreCompoundRP13:
    """Raw 13-byte XOR state deltas; peers must share state and preserve order."""
    def __init__(self, initial_state: bytes):
        initial_state = bytes(initial_state)
        if len(initial_state) != FRAME_BYTES:
            raise PreCompoundError("initial_state must be exactly 13 bytes")
        self._initial_state = initial_state
        self.state = initial_state

    def reset(self, checkpoint: bytes | None = None) -> None:
        value = self._initial_state if checkpoint is None else bytes(checkpoint)
        if len(value) != FRAME_BYTES:
            raise PreCompoundError("checkpoint must be exactly 13 bytes")
        self.state = value

    def encode_step(self, target_state: bytes) -> bytes:
        target = bytes(target_state)
        if len(target) != FRAME_BYTES:
            raise PreCompoundError("target_state must be exactly 13 bytes")
        delta = bytes(a ^ b for a, b in zip(self.state, target))
        self.state = target
        return delta

    def decode_step(self, delta: bytes) -> bytes:
        delta = bytes(delta)
        if len(delta) != FRAME_BYTES:
            raise PreCompoundError("delta must be exactly 13 bytes")
        self.state = bytes(a ^ b for a, b in zip(self.state, delta))
        return self.state

    def checkpoint(self) -> bytes:
        return self.state

@dataclass
class ReverseReversePointer:
    """One-edge XOR return pointer; deeper walks need one token per edge."""
    current: int
    def __post_init__(self):
        if not 0 <= self.current <= 0xFFFF:
            raise ValueError("current pointer must be u16")
        self.link = 0
    def hop(self, child: int) -> int:
        if not 0 <= child <= 0xFFFF:
            raise ValueError("child pointer must be u16")
        self.link = self.current ^ child
        self.current = child
        return self.current
    def reverse(self) -> int:
        self.current ^= self.link
        return self.current

def crc16_ccitt(data: bytes, initial: int = 0xFFFF) -> int:
    """CRC-16/CCITT-FALSE (poly 0x1021, init 0xFFFF)."""
    crc = initial & 0xFFFF
    for value in data:
        crc ^= value << 8
        for _ in range(8):
            if crc & 0x8000:
                crc = ((crc << 1) ^ 0x1021) & 0xFFFF
            else:
                crc = (crc << 1) & 0xFFFF
    return crc

class Fax80SigilGrid:
    """80x40 grid: visual bits interleaved with XOR-to-previous-row parity.

    Experimental raw row record: index(1) + pixels/parity(10) + CRC16(2).
    The next surviving row recovers one missing previous row. This is not
    general FEC and cannot recover adjacent missing rows.
    """
    WIDTH = 80
    HEIGHT = GRID_HEIGHT
    def __init__(self):
        self.rows = [0] * self.HEIGHT
        self._visual_rows = [0] * self.HEIGHT
    def set_sigil_pattern(self, pattern_40x40: list[int]) -> None:
        if len(pattern_40x40) != self.HEIGHT:
            raise ValueError("pattern must contain exactly 40 rows")
        previous = 0
        for row_index, value in enumerate(pattern_40x40):
            visual = int(value)
            if not 0 <= visual <= VISUAL_MASK:
                raise ValueError("each visual row must be a 40-bit unsigned integer")
            parity = visual ^ previous
            packed = 0
            for bit in range(VISUAL_BITS):
                packed |= ((visual >> bit) & 1) << (2 * bit)
                packed |= ((parity >> bit) & 1) << (2 * bit + 1)
            self.rows[row_index] = packed
            self._visual_rows[row_index] = visual
            previous = visual
    def pack_row(self, row_index: int) -> bytes:
        if not 0 <= row_index < self.HEIGHT:
            raise IndexError("row index must be 0..39")
        body = bytes((row_index,)) + self.rows[row_index].to_bytes(10, "big")
        return body + struct.pack(">H", crc16_ccitt(body))
    @staticmethod
    def unpack_row(record: bytes) -> tuple[int, int]:
        raw = bytes(record)
        if len(raw) != 13:
            raise ValueError("Fax-80 row record must be exactly 13 bytes")
        body = raw[:11]
        if crc16_ccitt(body) != int.from_bytes(raw[11:], "big"):
            raise ValueError("Fax-80 row CRC mismatch")
        index = body[0]
        if index >= GRID_HEIGHT:
            raise ValueError("Fax-80 row index must be 0..39")
        return index, int.from_bytes(body[1:], "big")
    @staticmethod
    def split_interleaved(packed: int) -> tuple[int, int]:
        visual = parity = 0
        for bit in range(VISUAL_BITS):
            visual |= ((packed >> (2 * bit)) & 1) << bit
            parity |= ((packed >> (2 * bit + 1)) & 1) << bit
        return visual, parity
    def heal_previous_row(self, surviving_row_record: bytes) -> tuple[int, int]:
        index, packed = self.unpack_row(surviving_row_record)
        if index == 0:
            raise ValueError("row zero has no preceding row")
        visual, parity = self.split_interleaved(packed)
        return index - 1, visual ^ parity
    def visual_row(self, row_index: int) -> int:
        if not 0 <= row_index < self.HEIGHT:
            raise IndexError("row index must be 0..39")
        return self._visual_rows[row_index]
