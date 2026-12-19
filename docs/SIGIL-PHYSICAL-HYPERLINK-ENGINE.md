# Sigil Physical Hyperlink Engine — Native Integration

**Repository:** `abbotkinney/RP13`  
**Status:** native semantic core implemented in JavaScript topology engine; wire interoperability and hardware negotiation remain pending  
**Authority:** `LWebMapEngine` and its existing `MapStore` / `topology-core`  
**This document supersedes the earlier reverse-pointer redesign framing in `REVERSE-REVERSE-NATIVE-DESIGN-AUDIT.md`.**

## 1. Correct mental model

A sigil is not merely a geographic anchor, QR image, or local address alias. It is a compact discovery map for a topology. Its entries can name resources, nodes, and candidate physical hyperlinks. A node resolving a sigil can discover a candidate edge, contact the remote endpoint, negotiate a link/session, and obtain a usable physical hyperlink.

The topology is the shared operational graph. The same graph is used for discovery, visualization, evidence tracking, and route selection. A browser map is only a projection. No separate "sigil map" or competing routing graph should be created.

The intended lifecycle is:

1. **Resolve sigil:** validate its table/directory identity and resolve a typed local target.
2. **Discover hyperlink:** install a candidate physical edge into the shared topology, initially directional and discovered.
3. **Negotiate:** contact the peer through an available transport and exchange the expected challenge/context.
4. **Confirm round trip:** record fresh bidirectional evidence. This makes the physical hyperlink traversable in both directions.
5. **Navigate:** route selection uses the same topology edge and its evidence/freshness.
6. **Compound updates:** precomputed state deltas update sigil/topology state efficiently, with sequence and checkpoint recovery.

Discovery is not authentication. A successful round trip is not authorization. A physical hyperlink is not a promise of permanent reachability; its evidence ages and must be refreshed.

## 2. Existing foundation in RP13 main

### Shared topology

- `lweb/map/map-store.js` owns the authoritative node/link/observation store.
- `lweb/map/map-engine.js` owns ingestion, the store/index, topology projection, and path selection.
- `lweb/map/topology-core.js` builds the graph and runs path selection on the same edge set shown to the map.
- `lweb/map/map-model.js` preserves provenance, transport, evidence, timestamps, round-trip data, membership, and authorization.
- MNP, RP13, R-LINK, APRS, CMOM, and crawler observations are projected into this same topology. Their claims are not automatically membership, reachability, or relay permission.

This is already the right foundation for physical hyperlinks. The missing piece was a native sigil-aware edge lifecycle, not another topology adapter.

### Codex and the extra byte

Current `codex/codex.json`, `codex/codex.py`, `codex/codex.js`, and `codex/CODEX.md` define:

- Batch prefix: one Codex version byte (`0x01`).
- RP13 item: profile byte `0x0D` followed by the unchanged 13-byte RP13 v1 frame.
- MNP item: profile byte `0x4D`, a 16-bit big-endian payload length, then UTF-8 JSON for schema `lweb.mnp/1`.
- RP13E item: profile byte `0x13` followed by its 19-byte payload slot.

Therefore:
- The RP13 profile-tagged item is 14 bytes (profile + 13-byte RP13).
- A complete one-item Codex batch is 15 bytes (batch version + profile + 13-byte RP13).
- MNP has its own profile discriminator and variable-length payload. It is dispatched to `LWebMapRuntime.import_mnp` / the shared topology import.

The MNP profile byte is a dispatch selector; it does not, by itself, decode an unspecified binary MNP radio format. The current checked-in MNP contract is a bounded JSON semantic bundle. If a separate physical MNP wire protocol is intended, its exact specification and golden bytes must be incorporated before claiming binary-wire interoperability.

The extra profile byte is not "wasted overhead": it is an explicit decoder/semantic route selector. It should remain a first-class part of the envelope contract. Pre-compounding belongs inside the selected semantic profile or its negotiated stream mode; it must not cause the receiver to guess a decoder from payload length or content.

## 3. Native implementation now present

### Reversible physical-link pointer

For 16-bit endpoint sigils:

`edgeToken = parentSigil XOR childSigil`

`otherEndpoint = currentEndpoint XOR edgeToken`

The token is an involution: applying it from either endpoint reaches the other. It is an edge token, not a magic multi-hop route. A multi-hop path is a sequence of edge tokens or a deterministic path over the shared topology.

Implemented in `lweb/map/sigil-hyperlink-core.js`:
- `encodeReversePointer(parent, child)`
- `reversePointerHop(current, edgeToken)`

### Sigil physical hyperlink lifecycle

`SigilHyperlinkCore` uses the existing `MapStore`, and `LWebMapEngine` exposes native operations:
- `discoverSigilHyperlink(input)`
- `beginSigilNegotiation(linkId, input)`
- `acceptSigilPeerChallenge(linkId, input)`
- `completeSigilNegotiation(linkId, input)`

Lifecycle:
- Discovery installs a directional `sigil-physical-hyperlink` edge.
- Negotiation binds the edge to a session ID, peer ID, table hash, and local challenge. The peer challenge is recorded separately before completion.
- Completion requires matching context, matching table hash, an echoed local challenge, the previously recorded peer challenge echoed back by the local side, and explicit bidirectional round-trip evidence.
- Only then is the edge made undirected and marked `verified` / `reachable-now` with RTT and observation time.
- The edge remains `authorization: not-authorized`. The implementation explicitly records `authenticated: false`; a transport/session security layer must establish identity and permission separately.

This is semantic engine support. It does not itself open a radio, send a challenge, generate cryptographic nonces, or prove that a remote peer is authentic. The transport supplies the exchange evidence.

### Pre-compounded transitions

`SigilTransitionEncoder` and `SigilTransitionReceiver` implement pre-compounded XOR state transitions:
- `xorDelta = priorState XOR nextState`
- Receiver reconstructs with `priorState XOR xorDelta`.
- Every stream has an ID, epoch, sequence, and fixed state width.
- A full checkpoint establishes or re-establishes state.
- The receiver rejects replay/duplicate sequence numbers, gaps, mismatched streams/epochs, and malformed payloads. It never applies a delta to an uncertain baseline.

This is a native state-transition primitive, not a replacement for the RP13 v1 13-byte frame and not a claim that XOR provides integrity or authentication. A transport/Codex profile must carry the stream metadata and record boundaries. Checkpoints need authentication in a protected deployment.

## 4. Why parity fax remains a profile of the same sigil model

The interleaved parity-pixel proposal belongs in the same sigil/resource pipeline:
- The sigil directory identifies the resource and its geometry/profile.
- The fax image model owns pixels, rows/tiles, content digest, and reconstruction status.
- A selected coding profile may use interleaved parity to repair a bounded erasure pattern.
- The resulting resource is exposed as a hyperlink target only after reconstruction and digest validation.

Parity is not universal packet-loss recovery. The earlier row-difference scheme repairs one missing predecessor row when the next row survives; it cannot repair arbitrary adjacent losses or every boundary row. The existing 80×60 framebuffer and its RP13 FAX_DELTA profile remain compatible. An 80×40 visual/parity layout is a different image geometry/coding profile, not a silent reinterpretation of the existing fax frame.

## 5. What is intentionally not claimed

- The current 13-byte RP13 v1 wire contract has not been changed.
- The Codex profile byte is not proof of peer identity.
- MNP JSON semantic import is not an arbitrary binary MNP decoder.
- A discovered sigil edge is not a negotiated physical link.
- A negotiated round trip is not cryptographic authentication or relay authorization.
- XOR deltas are not self-synchronizing and do not survive packet loss without sequence/checkpoint recovery.
- No radio, BLE, PSTN, acoustic, or LoRa hardware negotiation has been physically tested.

## 6. Verification

New tests are in `lweb/map/tests/sigil-hyperlink-core.test.js`. They cover:
- reversible one-edge pointer traversal;
- directional discovery followed by challenge-bound round-trip transition;
- rejection of wrong table hashes, challenge echoes, and one-way evidence;
- pre-compounded XOR round trip;
- duplicate/replay and sequence-gap rejection;
- checkpoint recovery.

The new JavaScript topology tests and the repository CI must pass before this semantic core is treated as release-ready. Python, C/firmware, and Canoe must then consume identical golden vectors before this becomes a cross-runtime wire capability.

## 7. Next integration work

1. Define the exact sigil directory/resource manifest and canonical digest binding.
2. Define the on-wire negotiation exchange using the existing Codex profile dispatch; allocate a new versioned profile or MNP message type rather than overloading `TABLE_PTR`.
3. Specify cryptographic peer/session authentication, replay/epoch handling, and authorization.
4. Add Python and C reference implementations and shared golden vectors for pointer and transition records.
5. Bind the fax geometry/profile and parity repair into the same resource lifecycle.
6. Wire the negotiation state machine to actual LoRa/BLE/IP transports and run loss, reorder, replay, restart, and RF interoperability tests.

The engine direction is now explicit: sigil discovery, physical hyperlink negotiation, reverse pointers, pre-compounded state, and fax/resource resolution all belong to one shared LWeb semantic graph and state machine.
