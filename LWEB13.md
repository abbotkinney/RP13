# LWeb13 — Open LoRa Web Protocol (v1 skeleton)

Status: **proposal / interoperable skeleton**, not a finalized public standard.
Branch: `lweb13-v1-open-join`

LWeb13 is a tiny hypertext bus. Clients cache templates, CSS, icons, fonts, and page structure locally. The radio carries page references and small state updates—not HTML, JavaScript, or arbitrary web documents.

## 1. Wire contract

- v1 web frame: exactly 13 bytes.
- All fields are unsigned bytes unless stated otherwise.
- Multi-byte integers are big-endian.
- Byte 0: high nibble = opcode; low nibble = sender node ID (0–15).
- Byte 1: page ID or operation-specific 8-bit reference.
- Byte 2: slot ID, action ID, or operation-specific 8-bit reference.
- Bytes 3–12: exactly 10 payload bytes.
- No encryption in v1. No confidentiality or sender authentication is provided.
- Receivers reject frames whose length is not exactly 13 bytes and ignore unknown opcodes.

**Compatibility note:** This LWeb13 web overlay uses the same 13-byte frame size as RP13, but it does not redefine existing RP13 spatial frame semantics. A deployment must identify which profile/opcode registry it is using. Do not feed LWeb13 web frames to an RP13 spatial decoder or vice versa without an explicit profile dispatcher.

### Opcode registry

| Opcode | Name | Byte 1 | Byte 2 | Bytes 3–12 |
|---|---|---|---|---|
| 0x0 | BEACON | node ID u16 | beacon subtype | caps u16 + template-set hash u32 + uptime u32 |
| 0x1 | WEB_OPEN | page ID | template ID | theme u8 + flags u8 + revision u16 + slug/template key 6B |
| 0x2 | WEB_PATCH | page ID | slot ID | chunk index u8 + chunk length u8 + up to 8 data bytes |
| 0x3 | WEB_ACTION | page ID | action ID | client ID u16 + action args 8B |
| 0x4 | FAX_DELTA | row index u8 | reserved (0) | XOR mask: 80 pixels, MSB-first |
| 0x5–0xF | RESERVED | — | — | Ignore unless a future specification assigns them |

BEACON's 16-bit node ID is the stable network identity; the header nibble is a compact on-air sender label. A deployment must assign unique active 4-bit labels within the local collision domain. If more than 16 simultaneous senders are needed, v1 needs a separately specified extended sender-ID scheme; do not silently overload the nibble.

### WEB_PATCH chunking

The first payload byte is a chunk index (0–255), the second is the number of valid data bytes (0–8), and the remaining eight bytes carry data. The receiver assembles chunks by (sender, page, slot, message generation) and expires incomplete assemblies. Each chunk carries its own valid length, so zero padding is never interpreted as content or as a message terminator. A v1 implementation must define a maximum assembled length and timeout locally; recommended initial limits are 2,048 bytes and 10 seconds. UTF-8 may cross chunk boundaries, so decode only after complete assembly. A message generation/sequence identifier is not present in this minimal skeleton; implementations must permit only one in-flight message per (sender, page, slot), or add a separately negotiated extension before supporting concurrent messages.

## 2. Cached page model

Each client ships with a local template registry:

- `template_id` selects a locally installed layout.
- `page_id` selects an instance of that template.
- `slot_id` selects a named text/value/status slot in that page.
- `action_id` selects a locally declared action handler.
- Server packets may update declared slots; they must not inject HTML or script.
- Render incoming text as text, never as HTML.

A client with an unknown template should show an “unsupported page/template” fallback and continue receiving other frame types.

## 3. Join flow

1. Listen on the configured transport.
2. Receive BEACON and record node ID, capabilities, template-set hash, and uptime.
3. If the template-set hash matches, render WEB_OPEN using the cached template.
4. If it differs, show a fallback or request the missing template over a higher-bandwidth local transport (Wi-Fi/USB). Do not assume LoRa can deliver the template.
5. Apply WEB_PATCH only to known page/slot pairs.
6. Send WEB_ACTION upstream when a user activates a declared control.
7. Treat all received values and actions as untrusted; validate ranges and rate-limit actions.

## 4. Four implementation modules

- **Transport adapter:** moves byte buffers. LoRa, UDP broadcast, USB serial, and WebSocket adapters must preserve packet boundaries or provide an outer framing layer.
- **Frame codec / dispatcher:** validates 13-byte length, extracts opcode/node label, rejects unknown opcodes, and dispatches by profile.
- **World state:** peer table, template registry, pages/slots, pending patch assemblies, and optional RP13 anchor state.
- **Transmit scheduler:** queues control/beacon and user actions ahead of best-effort patches/fax deltas; applies per-peer fairness and transport-specific airtime pacing.

### Transport caveat

A raw byte stream such as USB serial does **not** preserve 13-byte packet boundaries. It needs a sync/framing layer (for example, length + delimiter/escaping or a robust sync word) outside the 13-byte RF payload. UDP datagrams preserve boundaries. LoRa driver payload APIs generally preserve one application payload per radio packet, subject to the selected modem's actual payload and airtime limits.

The suggested 915 MHz settings are regional and hardware-dependent, not universal defaults. Configure frequency, bandwidth, spreading factor, coding rate, transmit power, duty-cycle/dwell-time limits, and antenna rules for the jurisdiction and radio module. A nominal 15 ms packet interval is not a general LoRa airtime guarantee.

## 5. v2 / RP-13E reservation

v1 is plaintext only. Do not set aside bits in byte 0 for an in-band v2 length change: v1's fixed 13-byte parser cannot safely infer a 19-byte frame from a 13-byte stream. RP-13E should be negotiated as a distinct transport/profile with an explicit frame length and version identifier outside the legacy 13-byte payload, or on a separately configured channel. v1 nodes must ignore unsupported profiles. No encryption implementation is included in this branch.

## 6. Non-goals and safety

- No general-purpose HTML/JavaScript transfer.
- No confidentiality, authentication, integrity, replay protection, or guaranteed delivery in v1.
- No sensitive personal data or credentials in frames.
- Open network actions can be spoofed; expose only harmless, rate-limited actions.
- XOR fax deltas require a known baseline and periodic full-frame/keyframe resynchronization after packet loss.

## 7. Implementation order

1. Freeze opcode and field registry.
2. Implement codec and golden test vectors in Python.
3. Implement browser decoder/renderer using local templates and text-only slot updates.
4. Implement UDP loopback transport and deterministic simulator.
5. Add USB serial framing, then LoRa adapter.
6. Add scheduler, packet-loss tests, template mismatch behavior, and interoperability vectors.
7. Only then validate on physical radios and document regional radio settings.

