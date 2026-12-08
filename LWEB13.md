# LWeb13 — Receiver-Resolved Reverse-Pointer Runtime

Status: implementation guide for the unified RP-13 v1 wire contract.
The normative frame layout is **RFC0001-DRAFT.md**. This document does not
define an alternate header, opcode layout, or packet length.

## Core rule

**Nodes do not text each other. They exchange reverse pointers and compact
state updates.** The network frame is exactly 13 bytes:
`[version:2 | opcode:6]` followed by a 12-byte opcode body. The receiver
supplies the context from local state: templates, anchor tables, page directory,
symbol/action definitions, and (where used) a framebuffer baseline.

The network does not carry HTML, CSS, icons, fonts, page markup, or a full UI.
Those are installed or cached locally.

## Receiver runtime

The executable reference implementation is `rp13_receiver.py`. Its tests are
in `tests/test_receiver_state.py`; the design and API are documented in
`RECEIVER_RUNTIME.md`.

### Local stores

1. **Peer/table registry**
   - `HELLO_BEACON` records a peer's 16-bit node ID and advertised anchor
     table CRC-32.
   - `TABLE_PTR` is resolved only with transport peer context, a matching
     local CRC-32, and an in-range anchor index.
   - CRC-32 detects accidental table mismatch; it is not authentication.

2. **Shared anchor table**
   - Canonical bytes are records of signed big-endian `i32 lat_e7` followed
     by signed big-endian `i32 lon_e7`.
   - The CRC-32 is calculated over the exact raw `anchors.bin` bytes.
   - A receiver must never guess at an index when hashes differ.

3. **FAX framebuffer**
   - The reference runtime holds a per-peer 80×60, one-bit framebuffer
     (600 bytes).
   - Each `FAX_DELTA` XORs one 10-byte row.
   - A baseline must be installed before deltas are applied. Packet loss can
     desynchronize a delta stream; the application must re-establish a known
     baseline before continuing after loss or reconnect.

4. **Cached UI templates**
   - Template IDs, legal slot IDs, and action IDs are registered locally.
   - Unknown templates, slots, and actions are rejected.
   - Received values are decoded as bounded UTF-8 text and are never treated
     as HTML or executable code.

5. **Page directory**
   - The canonical key is exactly `(node_id, page_id)`.
   - `WEB_OPEN` creates/replaces that exact entry only when its template is
     installed locally.
   - `WEB_PATCH_EX` updates only an already-existing exact host/page key.
   - Legacy `WEB_PATCH` is applied only if exactly one active directory entry
     has the indicated page ID; zero or multiple matches are dropped.
   - Entries expire under a configurable monotonic-time lease.

## Transport context

Some opcodes do not contain a sender node ID. The transport adapter must pass
the peer context for `TABLE_PTR` and `FAX_DELTA`; the runtime deliberately
does not infer the sender from packet contents. A transport that cannot provide
a stable peer context must define an explicit association policy before using
those opcodes.

## Running tests

```sh
python3 test_conformance.py
python3 -m unittest discover -s tests -v
```

The receiver-state tests cover host/page isolation, ambiguous legacy patch
rejection, lease expiry, anchor hash checks, FAX baseline/XOR behavior, and
local template/slot/action lookup. Passing software tests does not establish
radio interoperability, delivery guarantees, or regulatory compliance.

## Frozen wire contract

Do not revive the superseded prototype nibble-mode/sender-label header from
earlier LWeb13 notes. All current v1 implementations must follow
`RFC0001-DRAFT.md`, preserve the exact 13-byte frame, and treat the receiver's
local lookup/state engine as the source of UI meaning.
