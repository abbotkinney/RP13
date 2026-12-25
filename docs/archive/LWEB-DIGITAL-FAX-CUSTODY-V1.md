> Archive status: Proposed custody protocol; associated implementation is not integrated because of import, image-size, and QR-capacity defects.
> This file is retained for project history and design continuity only. It is not
> a normative protocol specification or evidence of production readiness.

# LWeb Digital Fax and Durable Custody v1

Implementation: executable subsystem candidate. Physical PSTN and RFC-0014 drivers remain transport/control adapters.

## Product definition

LWeb Digital Fax represents a 1-bit document or framebuffer as a canonical LWeb resource. It can move as RP13 row deltas over RF, Ghost SDR, Wi-Fi, USB, IP or an external fax gateway. The same resource can be rendered as a standard bilevel TIFF page. PSTN is one adapter, not the protocol.

## Wire and resource separation

- RP13 v1 remains exactly 13 bytes. Opcode 0x12 FAX_DELTA is header + big-endian row_y:u16 + 10-byte XOR mask.
- Target framebuffer: 80×60 pixels, 1bpp, exactly 600 bytes.
- LWFB v1 is a separate resource container. It carries transfer ID, origin/destination IDs, baseline/result CIDs, issue time, row bitmap, provenance node IDs and the exact original 13-byte RP13 frames. It is never passed to the RP13 decoder.
- Frames are ordered by row number and duplicates are rejected. XOR is not idempotent.
- A full reconstruction receipt is issued only after all 60 unique rows are applied against the exact 600-byte baseline.

## Durable custody

SQLite is the local durable outbox. It stores immutable bundle bytes, LWeb resource name, lifecycle state, signed receipt, release bit and append-only hash-chained custody events. The lifecycle QUEUED -> TRANSMITTED -> RECONSTRUCTED -> VERIFIED is enforced transactionally. A transport ACK cannot release custody. Only a trusted Ed25519 receiver receipt matching transfer identity, baseline CID, row coverage, destination and expected result CID can transition to VERIFIED/released.

The event hash chain is tamper-evident, not a remote signature or distributed consensus proof. Protect the database and signing keys.

## Control-plane boundary

LWebFaxService requires an injected authenticated-session verifier. The RFC-0014 adapter must pass authenticated origin identity only after its wake/authenticate/rendezvous checks. Caller ID, ANI/DNIS, TSI, DTMF, SEP, NSF and HELLO fields are not identity proof. RP13 HELLO is separately admitted by UnifiedRP13Engine before FAX_DELTA application.

This module consumes RFC-0014's authenticated session context; it does not implement that RFC's wake radio, BLE, Wi-Fi Aware, ephemeral-key handshake, replay store or PSTN call control. The exact RFC-0014 API/schema must be wired at the adapter boundary rather than guessed.

## Resource and topology integration

The bundle is published as an LWeb Resource Engine object under its canonical lweb:// name. The reconstructed 600-byte framebuffer is published as a separate resource. LWebMapRuntime projects transfer state, endpoints, CIDs and transport into its existing node/link/observation snapshot. The map is a projection and cannot independently mark custody verified.

## Digital fax document

digital_fax.py creates a 1728-pixel-wide bilevel TIFF using CCITT Group 4 compression. A high-error-correction QR code carries the exact binary LWFB bundle; the 80×60 framebuffer is enlarged using nearest-neighbor scaling for human inspection. A scanned image is not sender authentication. A fax gateway webhook still requires authenticated callbacks, replay/idempotency handling and receipt verification.

## Release boundaries

- No RP13 opcode or byte-layout changes.
- No claim of T.30 modem, V.21/V.27ter/V.29/V.17, T.38, PRI/SIP or PSTN hardware implementation.
- No implicit remote resource fetch.
- Resource namespace signature policy remains enforced by LWebResourceEngine.
- Receiver signature trust must be bound to an authenticated identity/key through the control plane.
- CI validates binary codecs, 600-byte reconstruction, SQLite restart durability, event-chain continuity, Ed25519 receipts, custody release, resource resolution, topology projection and Group 4 TIFF generation.
