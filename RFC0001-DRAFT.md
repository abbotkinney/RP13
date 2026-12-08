# RFC0001-DRAFT — RP-13 & LWeb13 Unified Wire Contract

Network Working Group — RP-13 Authors — Experimental Draft

## 1. Status and scope

This document defines the canonical v1 wire contract for RP-13 and LWeb13. It supersedes the prototype high-nibble mode / low-nibble node header. RP-13 is a reverse-pointer protocol: nodes exchange compact binary references and state, not chat messages. User interfaces, labels, templates, icons, and symbol dictionaries are resolved locally.

## 2. Universal frame

Every v1 frame is exactly 13 octets. Byte 0 is `[version:2 | opcode:6]`; bytes 1–12 are opcode-specific. All multibyte integers are big-endian.

- bits 7..6: version. `00` = v1 plaintext, exactly 13 bytes. `01` is reserved for a separately specified RP-13E v2 profile. `10` and `11` are reserved.
- bits 5..0: opcode, 0x00..0x3F.
- v1 receivers silently discard frames with version != 0, unknown opcodes, or length != 13.

Opcode ranges: 0x00..0x0F Core Mesh & Discovery; 0x10..0x1F RP-13 Spatial & Scanline; 0x20..0x2F LWeb13; 0x30..0x3F experimental/local extensions.

## 3. Opcode registry

### Core (0x00..0x0F)

**0x01 HELLO_BEACON** — bytes 1..2 node_id u16 (0x0001..0xFFFE; 0 and 0xFFFF reserved); bytes 3..4 caps_mask u16 (GPS=1, TABLE=2, FAX=4, WEB=8, RELAY=16); bytes 5..8 table_hash u32; bytes 9..12 uptime_s u32.

### RP-13 (0x10..0x1F)

**0x10 KEYFRAME_GPS** — bytes 1..2 node_id u16; bytes 3..6 lat_e7 i32; bytes 7..10 lon_e7 i32; bytes 11..12 tick u16. Coordinates are WGS84 degrees × 10^7.

**0x11 TABLE_PTR** — bytes 1..2 anchor_idx u16; bytes 3..4 dx_i16 (longitude delta in 1e-7 degree units); bytes 5..6 dy_i16 (latitude delta in 1e-7 degree units); bytes 7..8 state_id u16; bytes 9..12 aux[4]. The pointer is resolved only against the exact advertised local table hash and peer context.

**0x12 FAX_DELTA** — bytes 1..2 row_y u16; bytes 3..12 xor_mask[10], 80 pixels MSB-first. Apply XOR to a shared baseline. Loss can desynchronize the framebuffer; refresh/resync is required.

### LWeb13 (0x20..0x2F)

**0x20 WEB_OPEN** — byte 1 page_id u8; byte 2 tpl_id u8; bytes 3..4 origin node_id u16; byte 5 theme; byte 6 flags; bytes 7..12 slug_short[6], zero-padded ASCII route key. This is a local template key, not a URL transfer.

**0x21 WEB_PATCH** — byte 1 page_id; byte 2 slot_id; byte 3 chunk_idx; bytes 4..12 utf8_bytes[9]. This legacy-compatible field is a bounded slot-value fragment, not a chat channel. Implementations prioritizing pointer-only operation SHOULD reserve slot values as compact dictionary tokens and MUST NOT use it for free-form conversation. Render as text, never HTML.

**0x22 WEB_ACTION** — byte 1 page_id; byte 2 btn_id; bytes 3..4 sender_id u16; bytes 5..12 arg_bytes[8]. Action IDs and arguments are locally declared; do not interpret arbitrary bytes as executable code.

## 4. Canonical anchor-table hash

table_hash is IEEE CRC-32 (CRC-32/ISO-HDLC, polynomial reflected 0xEDB88320, init/final XOR 0xFFFFFFFF; Python zlib.crc32) over raw anchors.bin bytes. Each anchor is exactly 8 bytes: signed i32 big-endian lat_e7 followed by signed i32 big-endian lon_e7, in canonical table order. A receiver MUST NOT apply TABLE_PTR for a peer whose advertised table_hash differs from its local hash. CRC-32 detects accidental table mismatch; it is not authentication.

## 5. Transport

UDP: one 13-byte datagram per frame, default demo port 9150. WebSocket: one binary message per frame. Serial: byte stream requires explicit framing/resynchronization; a raw read is not guaranteed to return 13 bytes. LoRa: one application frame per packet where supported; verify modem limits, airtime, regional rules, and hardware configuration.

### Regional PHY profiles (examples, not universal defaults)

- `PHY_PROFILE_US915_FAST`: example North American profile using 915 MHz, 500 kHz bandwidth, SF7, CR 4/5, sync word 0x12. Frequency, EIRP, channel plan, dwell/airtime and device certification must be checked for the actual device and applicable FCC rules. This label is not a blanket compliance claim.
- `PHY_PROFILE_EU868_STD`: example EU868 profile using 868.1 MHz, 125 kHz bandwidth, SF7, CR 4/5, sync word 0x12. Duty-cycle, sub-band, power and listen-before-talk requirements vary by sub-band and equipment.
- AU915 and other regions require their own validated configuration. Never transmit using a profile outside its permitted region.

## 6. Open mesh, identity and security

node_id is a 16-bit protocol identifier in HELLO and KEYFRAME, not cryptographic identity. Deployments must manage uniqueness and collisions. Other opcodes without node_id rely on transport/peer context and peer-table association; transports that cannot identify a sender need a documented link-layer envelope or deployment constraint.

v1 is plaintext, unauthenticated, and has no integrity, replay protection, ACKs, or retransmission. Do not send secrets or sensitive coordinates. Version 1 RP-13E is reserved only; its 19-byte format, key exchange, nonce, authentication tag, and downgrade behavior are NOT specified here. V1 nodes drop ver != 0.

## 7. Conformance

Golden vectors are in `vectors.json`. Run `python3 test_conformance.py`. A passing software test does not certify radio compliance or physical interoperability.
