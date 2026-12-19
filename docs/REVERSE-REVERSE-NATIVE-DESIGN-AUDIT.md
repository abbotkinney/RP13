> **Superseded:** This was an initial framing that treated sigils primarily as pointer directories. The corrected architecture is documented in [SIGIL-PHYSICAL-HYPERLINK-ENGINE.md](SIGIL-PHYSICAL-HYPERLINK-ENGINE.md): sigils are topology discovery maps that establish physical hyperlinks through negotiation. Reverse pointers and pre-compounded state are native primitives inside that shared engine. Do not use this earlier document as the architecture direction.

# Native Reverse-Pointer Redesign — Source Audit and Integration Plan

**Repository:** `abbotkinney/RP13`  
**Audited target:** `main`  
**Status:** design audit; no wire-format changes authorized by this document  
**Purpose:** decide how pre-compounding, reversible pointers, and parity-bearing fax rows can become native engine capabilities without creating a second protocol stack.

## Executive decision

The current engine is a working 13-byte message/state protocol with a geographic anchor pointer. It is not yet a general reverse-pointer execution/addressing machine. The Woz-style proposal introduces a distinct and potentially useful primitive: a reversible transition token that can move between compact local identifiers without transmitting a full address or maintaining a conventional call stack.

The right direction is to evolve the canonical engine's addressing and state-transition model around a shared pointer algebra, not to bolt a parallel adapter beside it. However, raw XOR deltas cannot silently replace the canonical frame format. The transition representation, transport framing, reliability, and authentication are separate contracts and must be designed together.

No claim is made here that this redesign is implemented, merged into firmware, or physically validated.

## 1. Current canonical architecture

Source files inspected:

- `RFC0001-DRAFT.md`
- `rp13_codec.py`
- `rp13.h`
- `rp13_state_engine.py`
- `rp13_engine.py`
- `rp13_receiver.py`
- `gen_anchors.py`
- `lora_link.py`
- `lora_link_runtime.py`
- `lweb13_bus.py`
- `stateless_fax_bridge.py`
- `tests/test_reverse_pointer.py`
- `tests/test_receiver_state.py`
- `tests/test_stateless_fax_bridge.py`
- `woz_precompound.py`
- `tests/test_woz_precompound.py`

### Existing wire contract

- RP13 v1 is exactly 13 bytes: one version/opcode byte plus 12 opcode-specific bytes.
- `TABLE_PTR` is opcode 0x11. It carries a 16-bit anchor index, signed longitude/latitude deltas, a state ID and four auxiliary bytes.
- `FAX_DELTA` is opcode 0x12. It carries a 16-bit row index and a 10-byte XOR mask for an 80-pixel row.
- The codec, C header, JavaScript path and conformance vectors treat this as the canonical v1 wire contract.
- The RFC explicitly says that FAX_DELTA mutates a shared baseline and that loss can desynchronize the framebuffer.
- v1 has no authentication, replay protection, ACK or retransmission in the RP13 frame itself.

### Existing receiver/state behavior

- `StateEngine` owns peer leases, anchor table identity, templates, page slots, GPS state and per-peer fax framebuffers.
- A TABLE_PTR is admitted only with an unambiguous peer context, a live HELLO lease, and a matching nonzero anchor-table hash; its index is bounds-checked before coordinate resolution.
- A FAX_DELTA is admitted with peer context, FAX capability, a live peer lease, a valid row index and an installed 600-byte baseline. The receiver XOR-mutates the selected 10-byte row.
- The receiver is stateful. The protocol's reverse-pointer description does not mean the receiver is currently a stateless pointer machine.

### Existing transport behavior

- The reliable LoRa link wraps one unchanged 13-byte RP13 frame in a separate source/destination/sequence/CRC envelope.
- The host runtime uses stop-and-wait ACKs, retransmits the same sequence/envelope, and suppresses duplicate delivery to the RP13 engine.
- This is useful link reliability, but it is not cryptographic identity, end-to-end delivery proof, or a multi-hop store-and-forward mesh.
- The SX1262 firmware transports the reliable-link envelope; it does not implement a new RP13 pointer codec.
- The 13-byte RP13 frame, transport envelope and physical LoRa modem framing are distinct layers.

## 2. Audit of the three proposed primitives

### A. Pre-compounded state deltas

Mathematics:

`wire[n] = state[n-1] XOR state[n]`

`state[n] = state[n-1] XOR wire[n]`

This is correct when sender and receiver share the same initial state and apply transitions in exactly the same order.

**Advantages**
- The receiver needs only a bytewise XOR to reconstruct the next state.
- A repeated state becomes an all-zero delta.
- The sender can precompute the transition.
- The same primitive can operate on 13-byte state records, row blocks, pointer words or other fixed-width state.

**Failure modes / requirements**
- Loss, reordering, duplication or joining mid-stream causes state divergence unless the transport supplies ordered exactly-once delivery or the codec supplies sequence/checkpoint recovery.
- An all-zero delta is a no-op only inside a known pre-compounded stream. It is not a valid substitute for an ordinary RP13 frame and must not be passed to the v1 opcode decoder.
- A checkpoint must bind to a stream/session identity, epoch and sequence. A raw checkpoint byte string alone cannot prevent stale replay or cross-stream confusion.
- Compression must be measured against the actual baseline and workload. XOR deltas can be large or incompressible when the state changes substantially.
- CRC is error detection, not authentication.

**Decision:** adopt XOR state transitions as a native internal state-delta primitive. Do not redefine the existing v1 13-byte frame as an unframed XOR stream. A future negotiated stream mode may use transport packet boundaries or an explicit stream envelope, with checkpoints and sequence/replay rules.

### B. Reverse-reverse XOR pointers

The correct one-edge reversible representation is:

`link = parent XOR child`

`child = parent XOR link`

`parent = child XOR link`

This gives a reversible one-edge transition with one 16-bit link token. Applying the same XOR twice is an involution.

**Important limit:** one token identifies one edge. It does not encode an arbitrary-depth path or a two-level return unless the necessary edge token(s) are available. A walk over multiple edges needs one token per retained edge, a reversible path encoding, or deterministic reconstruction from a canonical table. Calling it zero-stack does not make the information about the path disappear.

**Existing mismatch:** the current TABLE_PTR is a geographic table lookup plus coordinate offsets. It is not a parent/child XOR edge. The current anchor table is generated in canonical order and its CRC-32 is used to ensure peers resolve the same indices. That table identity check is a useful foundation for a compact pointer namespace.

**Design opportunity:** define a canonical local pointer directory in which IDs identify nodes/resources/anchors and edge tokens encode reversible transitions. Keep the current geographic anchor table as one registered namespace/table, rather than assuming every pointer is a GPS coordinate.

**Decision:** make reversible pointer algebra part of the canonical addressing/state engine. Preserve legacy TABLE_PTR semantics for v1 interoperability until a versioned pointer-directory contract, golden vectors and migration behavior are approved.

### C. Interleaved parity-pixel fax sigils

The proposed 80×40 representation stores 40 visual bits and 40 XOR parity bits per row. For row (r), parity is:

`P[r] = V[r] XOR V[r-1]`

If row r survives, the prior visual row can be reconstructed as:

`V[r-1] = V[r] XOR P[r]`

The prototype's 13-byte record is 1 byte row index + 10 bytes interleaved visual/parity bits + 2-byte CRC-16/CCITT-FALSE.

**What it provides**
- One surviving row can reconstruct its immediate predecessor.
- The row record has local corruption detection.
- The parity is interleaved with visual bits, rather than stored in a separate parity packet.

**What it does not provide**
- It cannot recover two adjacent missing rows from only the next row.
- The first row has no predecessor; the last row has no following row to repair it.
- It is not a general erasure code and does not replace packet retransmission.
- The parity-bearing record is not the canonical RP13 FAX_DELTA frame. It uses all 13 bytes as a self-contained record with a different layout.
- The canonical LWeb fax path is 80×60 / 600 bytes, not 80×40. Existing FAX_DELTA already uses 10 bytes for 80 pixels and a 2-byte row index inside the standard 13-byte frame.

**Decision:** treat parity as a native fax tile/scanline coding option, but unify the image model and row geometry before choosing a wire representation. Support both the existing 80×60 compatibility framebuffer and alternative sigil/tile geometries at the image-state layer. Do not silently reinterpret opcode 0x12.

## 3. Physical-layer claims that need correction

- LoRa chirp modulation is handled by the modem. Ordinary SX1262 packet APIs expose packet payload bytes and radio status, not arbitrary application-controlled chirp polarity or per-symbol phase as free opcode bits.
- Inter-frame gaps can carry timing information only if a timing/framing profile explicitly defines tolerances, clock drift, collision behavior, and resynchronization. They are not free metadata on a normal packet link.
- GCR on the Apple II Disk II is a useful conceptual precedent for moving framing/clock constraints into encoding, but it does not mean LoRa application software can repurpose chirp physics without a modem/PHY redesign.
- A packet boundary can eliminate an in-payload length/header field when the transport guarantees packet boundaries. It does not eliminate opcode/profile identification across heterogeneous transports.

## 4. Consolidated target architecture

The target should have one engine and one authoritative semantic state model:

1. **Canonical namespace/table layer** — versioned anchor/resource/sigil directories with deterministic IDs and table digests.
2. **Pointer algebra** — direct references, geographic offsets, reversible XOR edge tokens, bounded path composition and reverse lookup.
3. **Transition codec** — canonical state snapshots and pre-compounded XOR deltas, with stream identity, epoch, sequence and checkpoint recovery.
4. **Fax/image state** — a geometry-independent image model with row/tile encoders: legacy 80×60 FAX_DELTA and parity-bearing 80×40/other tile profiles.
5. **Admission and trust** — validate profile, table generation, source context, sequence, bounds, lease and authorization before state mutation.
6. **Transport** — UDP, serial and LoRa carry the selected framed profile. Reliable link ACK/retry remains below the semantic engine; it must not be confused with authenticated delivery.
7. **Cross-runtime conformance** — Python reference, JavaScript Canoe runtime and C/ESP32 implementations consume identical golden vectors and produce identical semantic snapshots.

Adapters should remain only at genuine external boundaries (radio, serial, Google/fax providers, etc.). They should not be used to hide competing state engines or duplicate pointer semantics.

## 5. Required protocol decisions before changing canonical v1

1. Is the new pointer namespace global, per-cartridge, per-peer, or per-table-generation?
2. Does a pointer edge token identify a reversible parent-child edge, a transition between arbitrary states, or both under distinct types?
3. How is an edge token discovered, versioned and invalidated when the directory changes?
4. What state is shared at stream start, and how does a receiver join after missing frames?
5. What are the sequence width, wrap rules, replay window, checkpoint cadence and reset behavior?
6. Does the transport guarantee packet boundaries and ordering? If not, what stream framing is mandatory?
7. What is the image geometry/profile negotiation model, and how does 80×40 coexist with 80×60?
8. What happens when parity cannot repair an erasure? Define retransmission/fallback and image-completion semantics.
9. Which integrity/authentication profile protects pointer-table updates and stream checkpoints? CRC alone is insufficient.
10. How are v1 nodes kept interoperable and protected from interpreting experimental deltas as normal opcodes?

## 6. Integration and migration plan

### Phase 0 — Baseline (no wire change)
- Freeze current v1 golden vectors and capture current Python/JS/C semantic snapshots.
- Benchmark the existing TABLE_PTR and FAX_DELTA paths against representative pointer/fax workloads.
- Verify the existing reliable LoRa envelope's loss, duplicate, reorder and restart behavior independently of RP13 state admission.

### Phase 1 — Native pointer core
- Move the XOR edge algebra into the canonical pointer/addressing module used by the receiver and LWeb runtime.
- Add table-generation binding, reversible-edge tests, multi-hop/path composition tests and invalidation tests.
- Keep geographic TABLE_PTR resolution as a registered legacy namespace.
- Do not add a second receiver or codec.

### Phase 2 — Native pre-compounded transitions
- Add a transition stream object to the canonical state engine, not a standalone competing RP13 engine.
- Require stream ID, epoch, sequence and explicit checkpoint/reset.
- Reject gaps/replays or request checkpoint recovery; never silently apply a delta against uncertain state.
- Define transport framing independently from transition bytes.

### Phase 3 — Unified fax representation
- Define a common image object with geometry, bit order, tile/row identity and content digest.
- Implement legacy 80×60 conversion and parity-bearing row/tile profiles against the same object.
- Add burst-erasure tests for single, adjacent, first/last and randomly distributed row loss.
- Publish a resource only after complete reconstruction and digest verification.

### Phase 4 — Cross-runtime and firmware convergence
- Publish golden byte vectors and semantic-state vectors.
- Implement the same pointer and transition semantics in Python, JavaScript, C and supported firmware.
- Run conformance, fuzz, loss/reorder/replay tests and firmware builds.
- Only then amend the RFC and mark the profile interoperable.

### Phase 5 — Merge and release
- Integrate the approved native implementation directly into canonical `main`.
- Retire experimental duplicate paths only after all call sites and compatibility vectors migrate.
- Keep external transport/provider adapters at the boundary.
- Report software CI, deployment, and physical RF/fax testing separately.

## 7. Immediate findings / disposition

| Area | Current condition | Disposition |
|---|---|---|
| 13-byte RP13 v1 | Stable documented wire contract | Preserve for compatibility |
| Geographic TABLE_PTR | Anchor-index + offsets, stateful resolution | Retain as legacy namespace |
| XOR reverse pointer | Correct for one reversible edge | Promote into native pointer algebra after path semantics are specified |
| Pre-compounded XOR | Correct only with synchronized ordered state | Promote into native transition layer with epochs/sequences/checkpoints |
| 80×40 parity sigil | Can repair one missing predecessor row | Integrate as image coding profile, not raw RP13 v1 |
| Existing 80×60 fax | Canonical 600-byte framebuffer and 61-frame snapshot path | Preserve as compatibility profile |
| LoRa reliability | Separate source/destination/sequence/CRC envelope with stop-and-wait | Keep below semantic state; test failure/restart behavior |
| RP13E | Not a complete authenticated profile in canonical main | Do not treat CRC or experimental XOR as authentication |
| Chirp timing/opcode bits | Not exposed as free metadata by ordinary LoRa packet API | Requires separate PHY research; not assumed |

## 8. Verification status

This document is a source audit and design decision record. It does not claim the proposed native pointer algebra, transition stream, parity fax profile, cross-runtime port, or hardware behavior has been integrated or validated. The existing tests in the repository cover the current v1 engine and the standalone Woz experiment; new cross-runtime and fault-injection tests are required for the redesigned semantics.
