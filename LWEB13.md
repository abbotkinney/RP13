# LWeb13 — Reverse-Pointer Web Bus (v1)

Status: runnable prototype specification; not yet a ratified standard.
Branch: `lweb13-v1-open-join`

## Core rule

**Nodes do not send each other text, HTML, URLs, or DOM fragments. They send reverse pointers.** Every participant holds the same versioned symbol table locally. A 13-byte frame identifies a symbol in that table and supplies a compact state/parameter update. The receiver resolves the pointer locally and updates its cached UI.

The page, layout, labels, icons, CSS, fonts, and action definitions are installed/cached locally. The wire carries no page markup and no arbitrary text.

## 1. Exact 13-byte frame

All v1 frames are exactly 13 bytes; multi-byte integers are network byte order (big-endian).

| Bytes | Width | Field | Meaning |
|---|---:|---|---|
| 0 | 1 | header | high nibble = profile/mode; low nibble = sender label 0–15 |
| 1–2 | 2 | rev_ptr | u16 index into the shared local symbol table |
| 3–4 | 2 | dx | signed i16 parameter delta X; semantics defined by symbol |
| 5–6 | 2 | dy | signed i16 parameter delta Y; semantics defined by symbol |
| 7–8 | 2 | state_id | u16 enumerated state/action value |
| 9–12 | 4 | aux | four opaque bytes; interpretation is symbol-specific |

For the initial web profile, header high nibble `0x2` means REVERSE_POINTER. This deliberately matches the existing RP13 reverse-pointer frame layout. A pointer is not a text offset: it is a reference into shared receiver-side state.

### Symbol table

Each client installs a table with stable u16 indices. A record conceptually contains:

- `rev_ptr`: stable table index
- `kind`: page, UI element, action, icon, status indicator, map feature, etc.
- `template_id/page_id/slot_id`: local UI routing metadata
- `state_dictionary`: meanings of allowed `state_id` values
- `parameter_schema`: meaning/range/units for dx, dy and aux
- `table_revision/hash`: compatibility identity

Example local symbols (illustrative indices, not globally assigned):

| rev_ptr | Local symbol | state_id examples |
|---:|---|---|
| 1 | HOME_PAGE | 1=show, 2=hide |
| 2 | NETWORK_STATUS | 0=unknown, 1=online, 2=offline, 3=degraded |
| 3 | NODE_COUNT | state_id=display mode; aux contains numeric count |
| 4 | COMMUNITY_BOARD | 1=show, 2=hide |
| 5 | CHECK_IN_ACTION | 1=activate |
| 6 | SURF_CONDITIONS | state_id=condition enum; aux contains quantized measurements |

The receiver looks up `rev_ptr`, validates the state and parameters against that symbol's schema, then updates the local UI. It does not decode a message body.

## 2. Reverse-pointer semantics

- Both ends must use the same symbol table revision and index ordering.
- Unknown pointer: reject/ignore and increment an unknown-pointer counter.
- Unknown state for a known pointer: reject/ignore.
- `dx`, `dy`, and `aux` are binary parameters, not text.
- A pointer may resolve to a page, component, state variable, or action handler.
- User interaction sends a reverse pointer back upstream identifying the action symbol. No button label or text is transmitted.
- A symbol table mismatch must be detected at join time; do not guess pointer meanings.

## 3. Open join / discovery

A separate BEACON announces the sender's stable node ID, capabilities, and 32-bit symbol-table hash. The beacon is a 13-byte control frame in the LWeb13 profile; its payload layout is defined in the implementation README and golden tests. A matching hash permits immediate pointer resolution. A mismatch means the node can still participate in any explicitly compatible profile, but it must not interpret unknown UI pointers. It can fetch a symbol pack over a higher-bandwidth local transport later; v1 does not transfer markup over LoRa.

The 4-bit header sender label is a short local collision-domain label, not the stable global node ID. Only 16 labels are available concurrently in one collision domain.

## 4. Modules

1. **Transport adapter:** packet-preserving UDP datagrams, LoRa application payloads, or an explicitly framed serial byte stream.
2. **Pointer codec/router:** validates exact length, profile, pointer index, table revision, state, and parameter schema.
3. **World/UI state:** peer table, symbol table, cached templates, component states, and optional RP13 spatial anchors.
4. **Fair-share scheduler:** prioritizes join/control and user actions; rate-limits status updates and best-effort visual deltas.

## 5. Prototype transports

- UDP loopback: one datagram equals one 13-byte frame.
- WebSocket: one binary WebSocket message equals one 13-byte frame; the local bridge fans frames out to connected browser clients.
- USB serial: a byte stream needs a sync/framing layer; fixed 13-byte reads alone cannot recover alignment after byte loss.
- LoRa: one radio application payload per frame, subject to actual modem payload, airtime, duty-cycle/dwell-time, and regional rules.

The prototype uses localhost only. It does not claim that a browser can directly transmit raw UDP; the local Python bridge adapts WebSocket messages to UDP datagrams and back.

## 6. v2 reservation

v1 is plaintext and has no authentication, integrity, confidentiality, replay protection, or guaranteed delivery. RP-13E is reserved for v2 and must use a separately negotiated profile/length envelope; do not append bytes to the fixed 13-byte v1 frame and expect old parsers to infer a new length.

## 7. Prototype acceptance test

- Two browser clients connect to the local bridge.
- Both have identical local symbol tables.
- A pointer frame updates the same locally rendered component in both clients.
- Clicking a local control emits an action pointer (not text) and the bridge relays it.
- Unknown pointers and invalid state IDs are rejected.
- Packet counters and last-frame hex are visible.
