#!/usr/bin/env python3
"""SLIP-framed serial hello-world for the RP-13/LWeb13 reference engine."""
from __future__ import annotations
import argparse
import sys
import time
import rp13_codec as codec
from rp13_state_engine import ApplyResult, StateEngine

SLIP_END = 0xC0
SLIP_ESC = 0xDB
SLIP_ESC_END = 0xDC
SLIP_ESC_ESC = 0xDD

def slip_encode(frame: bytes) -> bytes:
    """Wrap one exact 13-byte RP-13 frame in SLIP transport delimiters."""
    if len(frame) != codec.FRAME_SIZE:
        raise ValueError("RP-13 frame must be exactly 13 bytes")
    out = bytearray([SLIP_END])
    for byte in frame:
        if byte == SLIP_END:
            out.extend((SLIP_ESC, SLIP_ESC_END))
        elif byte == SLIP_ESC:
            out.extend((SLIP_ESC, SLIP_ESC_ESC))
        else:
            out.append(byte)
    out.append(SLIP_END)
    return bytes(out)

class SlipDecoder:
    """Incremental SLIP decoder with bounded frame storage and resync."""
    def __init__(self):
        self.buffer = bytearray()
        self.escaped = False
        self.discard = False

    def feed(self, data: bytes):
        frames = []
        for byte in data:
            if byte == SLIP_END:
                if not self.discard and not self.escaped and len(self.buffer) == codec.FRAME_SIZE:
                    frames.append(bytes(self.buffer))
                self.buffer.clear()
                self.escaped = False
                self.discard = False
                continue
            if self.discard:
                continue
            if self.escaped:
                if byte == SLIP_ESC_END:
                    self.buffer.append(SLIP_END)
                elif byte == SLIP_ESC_ESC:
                    self.buffer.append(SLIP_ESC)
                else:
                    self.discard = True
                self.escaped = False
            elif byte == SLIP_ESC:
                self.escaped = True
            else:
                self.buffer.append(byte)
            if len(self.buffer) > codec.FRAME_SIZE:
                self.discard = True
        return frames

def hello_world_frames(host_id=7, page_id=1, template_id=1, slot_id=1):
    """Open a local page, then independently set its status slot to READY."""
    return (
        codec.pack_web_open(page_id, template_id, host_id, 0, 0, "demo"),
        codec.pack_web_patch_ex(host_id, page_id, slot_id, "READY"),
    )

def make_receiver():
    engine = StateEngine(codec.pack_anchor(0, 0))
    engine.register_template(1, slots={1}, actions={1})
    return engine

def receive_frames(port, timeout_s):
    engine = make_receiver()
    decoder = SlipDecoder()
    deadline = time.monotonic() + timeout_s
    while time.monotonic() < deadline:
        chunk = port.read(64)
        if not chunk:
            continue
        for frame in decoder.feed(chunk):
            outcome = engine.apply_frame(frame, int(time.monotonic() * 1000))
            print(f"RX {frame.hex()} -> {outcome.reason.value}")
            if outcome.reason is ApplyResult.APPLIED and outcome.opcode == codec.OP_WEB_PATCH_EX:
                print(f"LOCAL UI: page={outcome.page_id} slot={outcome.slot_id} value={outcome.value}")
                return 0
    print("Timed out waiting for WEB_PATCH_EX", file=sys.stderr)
    return 1

def send_frames(port):
    for frame in hello_world_frames():
        port.write(slip_encode(frame))
        port.flush()
        print(f"TX {frame.hex()} ({len(frame)}-byte RP-13 frame)")
        time.sleep(0.15)

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("role", choices=("send", "receive"))
    parser.add_argument("--port", required=True, help="serial device, e.g. /dev/ttyUSB0 or COM4")
    parser.add_argument("--baud", type=int, default=115200)
    parser.add_argument("--timeout", type=float, default=30.0)
    args = parser.parse_args()
    try:
        import serial
    except ImportError:
        parser.error("pyserial is required: python -m pip install pyserial")
    with serial.Serial(args.port, args.baud, timeout=0.1, write_timeout=2) as port:
        if args.role == "send":
            send_frames(port)
            return 0
        return receive_frames(port, args.timeout)

if __name__ == "__main__":
    raise SystemExit(main())
