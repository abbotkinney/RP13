# RP13 — Reverse-Pointer 13

Experimental fixed-length 13-byte binary protocol for receiver-side lookup tables, telemetry references, and XOR scanline updates.

**Important meaning:** RP13 is a reverse-pointer protocol, not a text-message or chat protocol. A frame carries compact references (such as an anchor index, row index, state ID, and deltas). The receiver resolves those references against matching local tables/state. The bytes are not intended to be rendered as received text.

## Files
- `SPEC.md`: byte-level draft specification.
- `rp13_codec.py`: strict reverse-pointer encoder and receiver-side resolver.
- `tests/test_reverse_pointer.py`: repeatable round-trip and rejection tests.
- `gen_anchors.py`: geographic anchor-grid generator.
- Running `gen_anchors.py` creates `anchors.rs`, `anchors.py`, `anchors.js`, `anchors.bin`, and `anchors.json`.
- `rp13_lora_bridge.ino`: ESP32 USB serial ↔ LoRa bridge starter.
- `index.html`: standalone viewer and simulator.
- `live_bridge.py`: webcam/synthetic scanline source with WebSocket, UDP, and optional serial output.

## Repeatable reverse-pointer test
From the repository root:

```sh
python3 -m unittest discover -s tests -v
python3 gen_anchors.py
```

The test creates a shared anchor grid, encodes known coordinates as a 13-byte reverse-pointer frame, decodes it using the receiver's anchor table, and asserts the reconstructed E7 coordinates exactly match the source. It also checks all four configured map corners and rejects malformed frames, unknown pointers, wrong modes, and i16 overflow.

## Quick start
Run `python3 gen_anchors.py` to generate matching anchor artifacts. Start the viewer with `python3 -m http.server 8080`, open `http://localhost:8080`, and click **Run simulator**. For the Python bridge install `websockets`, `pyserial`, and optionally `opencv-python`; run `python3 live_bridge.py` or add `--serial /dev/ttyUSB0`.

**Prototype warning:** RP13 has no authentication, encryption, integrity check, acknowledgements, or retransmission. Do not send sensitive data. Configure LoRa pins and regional radio parameters for the exact board and comply with local spectrum rules. XOR video requires a shared baseline and can diverge after packet loss; periodic full-row refresh/resynchronization is needed. Both ends must use identical anchor tables and ordering.
