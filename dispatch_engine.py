"""256-entry header dispatch profile layered over the normative Section 10 engine.

The RFC remains authoritative. This module removes the opcode-selection chain at
the public entry point; StateEngine remains the admission/reference implementation
for ordered identity, prerequisite, lease, and mutation semantics.
"""
from __future__ import annotations

from typing import Callable
import rp13_codec as codec
from rp13_state_engine import ApplyOutcome, ApplyResult, StateEngine

Handler = Callable[["DispatchStateEngine", bytes, int, int | None], ApplyOutcome]


def _drop(engine: "DispatchStateEngine", frame: bytes, now_ms: int,
          peer_id: int | None) -> ApplyOutcome:
    return engine._result(ApplyResult.DROP_MALFORMED)


def _handler_for(opcode: int) -> Handler:
    # Distinct table entries make the opcode map explicit. The authoritative
    # StateEngine performs all RFC validation and ordered gates.
    def dispatch(engine: "DispatchStateEngine", frame: bytes, now_ms: int,
                 peer_id: int | None) -> ApplyOutcome:
        return StateEngine.apply(engine, frame, now_ms, peer_id=peer_id)
    dispatch.__name__ = f"dispatch_{opcode:02x}"
    return dispatch


DISPATCH: tuple[Handler, ...] = tuple(
    _handler_for(opcode) if opcode in codec.KNOWN_OPS else _drop
    for opcode in range(256)
)


class DispatchStateEngine(StateEngine):
    """StateEngine-compatible receiver with direct 256-slot byte-0 dispatch."""

    def apply(self, frame: bytes, now_ms: int, peer_id: int | None = None) -> ApplyOutcome:
        if not isinstance(frame, (bytes, bytearray)) or len(frame) != codec.FRAME_SIZE:
            return self._result(ApplyResult.DROP_MALFORMED)
        return DISPATCH[frame[0]](self, bytes(frame), now_ms, peer_id)
