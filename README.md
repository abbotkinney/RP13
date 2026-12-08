# RP13 — Reverse-Pointer 13

Experimental fixed-length 13-byte wire protocol for receiver-side lookup tables, telemetry, and XOR scanline updates.

## Files
- `SPEC.md`: byte-level draft specification.
- `gen_anchors.py`: geographic anchor-grid generator.
- Running `gen_anchors.py` creates `anchors.rs`, `anchors.py`, `anchors.js`, `anchors.bin`, and `anchors.json`.
- `rp13_lora_bridge.ino`: ESP32 USB serial ↔ LoRa bridge starter.
- `index.html`: standalone viewer and simulator.
- `live_bridge.py`: webcam/synthetic source with WebSocket, UDP, and optional serial output.

## Quick start
Run `python3 gen_anchors.py` to generate matching anchor artifacts. Start the viewer with `python3 -m http.server 8080`, open `http://localhost:8080`, and click **Run simulator**. For the Python bridge install `websockets`, `pyserial`, and optionally `opencv-python`; run `python3 live_bridge.py` or add `--serial /dev/ttyUSB0`.

**Prototype warning:** RP13 has no authentication, encryption, integrity check, acknowledgements, or retransmission. Do not send sensitive data. Configure LoRa pins and regional radio parameters for the exact board and comply with local spectrum rules. XOR video requires a shared baseline and can diverge after packet loss; periodic full-row refresh/resynchronization is needed. Both ends must use identical anchor tables.