# RP-13 / LWeb13 Architecture

**Status:** architectural contract; non-normative relative to `RFC0001-DRAFT.md`.
**Scope:** the three durable implementation tiers and the four clarified contracts.

> The network does not transmit the game. The network transmits what changed in the game.

## Tier 1 — Ether-13 (frame contract)

- Every RP-13 v1 frame is exactly 13 octets: one header octet and twelve payload octets.
- Header: `version[7:6] | opcode[5:0]`; multibyte fields are big-endian.
- Transport framing (serial delimiters, UDP datagrams, radio packets) is outside the RP-13 frame and MUST NOT change its 13-octet length.
- The minimal LWeb13 application profile requires `0x20 WEB_OPEN`, `0x22 WEB_ACTION`, and `0x23 WEB_PATCH_EX`. This does not reserve or remove any other RFC opcode. Existing core, spatial, and legacy opcodes remain part of the base RFC.
- No variable-length frame, in-frame option area, protocol chunking, sequence/reassembly extension, or new Game Mode opcode is defined here.

The existing RFC is the sole normative wire authority. This document does not redefine field offsets or opcode semantics.

## Tier 2 — Local Expansion Model (surface contract)

Templates, anchor tables, atom dictionaries, and application manifests are provisioned locally. Frames identify a host/page/slot or action; the receiver expands those references against its installed local assets.

- A template ID selects a locally installed template.
- A slot update targets one registered `(node_id, page_id, slot_id)`.
- A `WEB_PATCH_EX` value is at most eight bytes and remains either the existing literal UTF-8 form or the existing `0xFF | dict_version | atom_1:u16be | atom_2:u16be | atom_3:u16be` form.
- The atom sentinel layout is not reinterpreted as arbitrary bitfields.
- Local simulation and animation may continue between network updates. They must be bounded and deterministic where shared state depends on them.
- A receiver may gracefully tolerate delayed or absent independent patches; it must not invent a transport-level reassembly protocol.

### Atom compatibility

- Unknown atom in a required slot: reject the entire patch with `DROP_PREREQ_MISMATCH`.
- Unknown atom in an optional application event: ignore that event without changing state.
- Unknown or mismatched dictionary version: reject the atom payload.
- Noncanonical/invalid padding: reject the atom payload.
- State bundles are validated in full before any effects are committed. Partial application is forbidden.

## Tier 3 — Gateway + 3-Gate Admission (distribution contract)

Only gateways translate HTTPS, APIs, webhooks, MQTT, or other external services into RP-13 frames. Endpoints remain useful with preinstalled assets and local state.

Every inbound state-changing frame passes these gates before mutation:

1. **Identity:** evidence comes from the receiving transport or trusted gateway context. RP-13 v1 itself contains no authentication material and does not prove sender identity.
2. **Prerequisites / Bounds:** validate frame shape, opcode semantics, template, target slot/action, dictionary version and atom IDs, and all application bounds.
3. **Lease:** verify the relevant peer/page capability is current. Only the established RFC lease-renewal rules apply.

The reference receiver currently implements protocol-level identity/attribution and lease checks as defined by the RFC. A deployment requiring authenticated identity must supply trusted peer context from its transport/gateway integration. Do not describe plaintext v1 frames as authenticated or encrypted.

## Conformance and publication rules

- `RFC0001-DRAFT.md` remains the sole normative protocol source and is not modified by this architecture or Game Mode.
- `vectors.json` is the shared byte/admission conformance contract.
- Python is the executable reference; JS, C, and ESP32 ports conform to the RFC and shared vectors.
- Tests verify conformance; tests do not authorize behavior that conflicts with the RFC.
- No performance claim is valid without identifying hardware, transport configuration, measurement method, and test workload.
- Report delivered events separately from correctly applied state changes. Simulated transport measurements must be labeled simulated.

## Application profiles

Gaming and geocaching are application profiles above the three tiers. They define local entities, slots, state bundles, and simulation rules; they do not alter the frame, opcode table, or admission pipeline.
