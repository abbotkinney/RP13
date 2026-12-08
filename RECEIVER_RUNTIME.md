# RP-13 Receiver Runtime

The 13-byte wire format is deliberately context-light. The receiver is responsible
for resolving every pointer against locally installed state. This module is the
first executable reference implementation of that contract.

## Local state owned by the receiver

- **Anchor table:** load canonical `anchors.bin` bytes; records are exactly
  eight bytes (big-endian signed latitude/longitude E7). CRC-32/ISO-HDLC is
  calculated over the raw bytes. `TABLE_PTR` is accepted only when the
  peer's most recent `HELLO_BEACON.table_hash` equals the local hash and
  the anchor index is in range.
- **FAX baseline:** one 600-byte 80×60, 1-bit framebuffer per transport peer.
  A baseline must be explicitly installed before deltas are accepted. Each
  `FAX_DELTA` XORs exactly one 10-byte row. Packet loss can desynchronize it;
  the transport/application must arrange a fresh baseline before continuing.
- **Template registry:** template IDs, legal slot IDs, and action IDs are
  installed locally. Unknown templates, slots, and actions are rejected.
- **Page directory:** entries are keyed by exactly `(node_id, page_id)`.
  `WEB_OPEN` selects an installed template and starts the lease. `WEB_PATCH_EX`
  mutates only the exact existing key. Legacy `WEB_PATCH` is accepted only
  when exactly one live directory entry has that page ID.
- **Lease expiry:** directory and peer observations expire after the configured
  monotonic-time lease. Entries are observations, not authenticated identities.

## API

```python
from rp13_receiver import ReceiverState
state = ReceiverState(open("anchors.bin", "rb").read())
state.register_template(1, slots={1, 2, 3}, actions={1, 2})
state.process(hello_frame)
state.process(table_ptr_frame, peer_id=7)
state.process(web_open_frame)
state.process(web_patch_ex_frame)
state.install_fax_baseline(peer_id=7, baseline=bytes(600))
state.process(fax_delta_frame, peer_id=7)
state.expire()
```

`process` returns a small event dictionary; it never interprets packet bytes as
HTML or executable code. The transport must provide `peer_id` for opcodes whose
wire layout omits sender identity (`TABLE_PTR` and `FAX_DELTA`). This runtime
does not add bytes, alter opcode layouts, or claim reliable delivery.
