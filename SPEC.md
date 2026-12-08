# RP13 Wire Protocol Specification

**Version:** 0.2-draft | **Frame:** exactly 13 bytes | **Byte order:** big-endian

RP13 means **Reverse-Pointer 13**. It is a compact binary reference protocol, not a received-text-message protocol. The sender and receiver share lookup tables or state. Frames identify entries and carry small deltas; the receiver resolves the pointer locally. The protocol does not define chat, SMS, text strings, or arbitrary message bodies.

## Common layout

| Offset | Size | Field |
|---:|---:|---|
| 0 | 1 | Header: high nibble mode, low nibble node ID |
| 1–2 | 2 | Mode-specific u16 pointer/reserved field |
| 3–12 | 10 | Mode-specific binary payload |

Reject frames that are not exactly 13 bytes.

## Mode 0x1 — absolute location keyframe

| Offset | Size | Field | Type |
|---:|---:|---|---|
| 0 | 1 | header | u8 |
| 1–2 | 2 | reserved | u16 |
| 3–6 | 4 | latitude | i32, degrees × 10^7 |
| 7–10 | 4 | longitude | i32, degrees × 10^7 |
| 11–12 | 2 | tick | u16 rolling counter |

Validate latitude (−90..90) and longitude (−180..180).

## Mode 0x2 — reverse-pointer location/state reference

| Offset | Size | Field | Type |
|---:|---:|---|---|
| 0 | 1 | header | u8 |
| 1–2 | 2 | rev_ptr | u16 anchor-table index |
| 3–4 | 2 | dx | i16 longitude delta, degrees × 10^7 |
| 5–6 | 2 | dy | i16 latitude delta, degrees × 10^7 |
| 7–8 | 2 | state_id | u16 receiver-side state/dictionary index |
| 9–12 | 4 | aux | opaque binary bytes |

Reconstruct `lon_e7 = anchor.lon_e7 + dx` and `lat_e7 = anchor.lat_e7 + dy`. Both endpoints must use identical anchor tables and ordering. **The reverse pointer refers to receiver-held data; it does not point to a text message.** `aux` is four opaque bytes, not a text field. One 1e-7 degree unit is about 1.11 cm north/south; east/west scale varies with latitude. i16 spans −32768..32767 units (about ±364 m north/south), not a universal 327 m radius. Reject overflow; never silently clamp.

## Mode 0x3 — 80-pixel XOR scanline

| Offset | Size | Field | Type |
|---:|---:|---|---|
| 0 | 1 | header | u8 |
| 1–2 | 2 | row_ptr | u16 framebuffer row |
| 3–12 | 10 | xor_mask | 80 bits, MSB-first |

Apply `framebuffer[row][i] ^= xor_mask[i]`. Sender and receiver need a shared baseline. Packet loss can desynchronize a row; periodic full-row refresh or framebuffer reset/rebuild is required. A GPS keyframe does not resynchronize video.

## Transport notes
- UDP: one 13-byte datagram; demo port 9150.
- USB serial: continuous byte stream; handle partial reads and maintain framing.
- WebSocket: demo sends one binary message per frame.
- LoRa: one frame per radio payload. Frequency, bandwidth, spreading factor, power, airtime, antenna, and regional compliance depend on hardware and jurisdiction; verify before transmitting.

## Security and reliability
This prototype is unencrypted and unauthenticated. Frames can be observed, forged, replayed, or modified; node ID is not identity. Do not transmit sensitive data. No ACK/retry behavior is defined. Add a separately specified authenticated profile before use on shared or hostile links.

## Receiver validation
Require 13 bytes; reject unsupported modes, invalid pointers, invalid GPS ranges, signed-delta overflow, and out-of-range rows. Unknown state IDs must be treated as unknown data, not trusted commands.

## Test status
Run `python3 -m unittest discover -s tests -v` for the receiver-side reverse-pointer round-trip tests. This validates the software codec and anchor math only; it does not validate RF delivery or physical hardware.

**Status:** experimental draft; interoperability and hardware testing remain outstanding.
