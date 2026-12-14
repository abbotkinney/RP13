# RP13 — Reverse-Pointer 13

Experimental fixed-length 13-byte binary protocol for receiver-side lookup tables, telemetry references, and XOR scanline updates.

**Important meaning:** RP13 is a reverse-pointer protocol, not a text-message or chat protocol. A frame carries compact references (such as an anchor index, row index, state ID, and deltas). The receiver resolves those references against matching local tables/state. The bytes are not intended to be rendered as received text.

## Files
- `SPEC.md`: byte-level draft specification for the fixed 13-byte RP13 frames.
- `CHIRP-ALPHABET.md`: research and protocol-family design for Chirp packet traffic.
- `CHIRP-DATA-FRAME.md`: independent one-way-capable Chirp Data Frame v1 specification.
- `chirp_data_codec.py`: binary CDF v1 encoder/decoder; independent of RP13 and radio hardware.
- `chirp_data_runtime.py`: transport-neutral packet sender and bounded fragment reassembler with expiry, duplicate handling, and memory limits.
- `chirp_data_udp.py`: UDP datagram adapter/reference transport; one datagram carries one CDF packet.
- `chirp_data_serial.py`: USB CDC/UART stream adapter using a two-byte big-endian length prefix; no pyserial dependency in the framing layer.
- `tests/test_chirp_data_codec.py`: CDF golden-vector, validation, fragmentation-metadata, and unknown-kind tests.
- `tests/test_chirp_data_runtime.py`: sender budgeting, out-of-order reassembly, duplicate/conflict handling, expiry, and resource-limit tests.
- `tests/test_chirp_data_udp.py`: localhost UDP send/receive, fragmentation round-trip, and packet-budget tests.
- `tests/test_chirp_data_serial.py`: stream framing, fragmented CDF round-trip, and truncation/length validation tests.
- `rp13_codec.py`: strict reverse-pointer encoder and receiver-side resolver.
- `tests/test_reverse_pointer.py`: repeatable round-trip and rejection tests.
- `gen_anchors.py`: geographic anchor-grid generator.
- `anchors.js` is the committed browser-side shared anchor table (1,590 entries, 30 × 53); rerun `python3 gen_anchors.py` after changing the geographic grid to regenerate `anchors.rs`, `anchors.py`, `anchors.js`, `anchors.bin`, and `anchors.json`.
- `rp13_lora_bridge.ino`: ESP32 USB serial ↔ LoRa bridge starter.
- `index.html`: standalone viewer and simulator.
- `live_bridge.py`: webcam/synthetic scanline source with WebSocket, UDP, and optional serial output.

## Repeatable reverse-pointer test
From the repository root:

```sh
python3 -m unittest discover -s tests -v
python3 gen_anchors.py
```

The test creates a shared anchor grid, encodes known coordinates as a 13-byte reverse-pointer frame, decodes it using the receiver's anchor table, and asserts the reconstructed E7 coordinates exactly match the source. The browser viewer loads the same generated `anchors.js` table and resolves live mode-0x2 frames against it. It also checks all four configured map corners and rejects malformed frames, unknown pointers, wrong modes, and i16 overflow.

## Quick start
Open the [live browser viewer](https://raw.githack.com/abbotkinney/RP13/main/index.html) (the CDN preview may show a one-time confirmation page). Click **Run local simulator** to watch the browser create and resolve real 13-byte reverse-pointer frames against all 1,590 generated anchors. To connect a live local bridge, install `websockets`, `pyserial`, and optionally `opencv-python`; run `python3 live_bridge.py --simulate`, then click **Connect live bridge** in the viewer. The bridge emits reverse-pointer GPS references plus XOR scanline updates over WebSocket, UDP broadcast, and optional USB serial.

**Prototype warning:** RP13 has no authentication, encryption, integrity check, acknowledgements, or retransmission. Do not send sensitive data. Configure LoRa pins and regional radio parameters for the exact board and comply with local spectrum rules. XOR video requires a shared baseline and can diverge after packet loss; periodic full-row refresh/resynchronization is needed. Both ends must use identical anchor tables and ordering.


## Optional WebGPU receiver

The root [`index.html`](index.html) is the live Venice receiver. It uses GPU-resident compute/render for pointer history and the XOR framebuffer, with no framebuffer readback. See [`docs/WEBGPU-RECEIVER.md`](docs/WEBGPU-RECEIVER.md) for the free local WebSocket setup, map scope, USB serial path, security limits, and run instructions. The 13-byte wire format is unchanged.


Phone deployment: see [docs/PHONE-LOCAL-HTTPS.md](docs/PHONE-LOCAL-HTTPS.md) for the no-signup local HTTPS/WSS setup using Caddy's local CA.
