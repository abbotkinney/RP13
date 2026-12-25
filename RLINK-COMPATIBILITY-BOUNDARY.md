# RP13 Compatibility Boundary with RP13E and R-LINK

**Status:** documentation-only integration boundary. No RP13 v1 wire changes.

## RP13 remains the smallest legacy format

RP13 remains exactly the existing 13-byte Reverse-Pointer frame. Its current opcode/mode meanings, byte offsets, anchor tables, dictionary semantics and generated assets remain owned by the RP13 system repository.

RP13 v1 does not provide native authentication, encryption, integrity protection, replay defense, acknowledgement or retransmission. A node ID in the frame is not cryptographic identity. Do not use a raw RP13 frame over an untrusted/shared network for privileged or sensitive operations.

## R-LINK integration

R-LINK is vendored under rlink/ in the RP13 system repository. It consumes RP13 frames through a compatibility adapter; Reticulum is the first selected Phase 2 carrier. It may:
- validate the exact 13-byte length and existing mode-specific constraints;
- resolve pointers using the matching local RP13 tables;
- preserve the original 13 bytes as an opaque application frame when relaying;
- expose normalized semantics to gateways and LWeb;
- report the adapter's actual security and reliability properties.

It must not:
- add fields to or reorder the 13-byte frame;
- repurpose a mode/opcode;
- treat a node ID as proof of identity;
- silently truncate or reinterpret pointer fields;
- claim RP13 v1 is authenticated merely because it is carried by an R-LINK process.

## RP13E protected-profile boundary

RP13E names a proposed protected admission profile inside the single UnifiedRP13Engine. It is not a second engine, runtime, or service authority. Any historical external RP13E repository is provenance only: it is not an active source of truth, build input, or runtime dependency. Only code and specifications reviewed and present in this RP13 repository may be used by the project.

The protected profile may wrap an unchanged 13-byte RP13 core with a separately versioned security envelope. That envelope is not currently a ratified wire format. The 42/43-byte experiment in RP13 PR #36 is draft, non-normative, and parked; the older 19-byte x256 experiment is also non-normative and uses a 3-byte authentication tag. Neither is the Phase 1 server ingress path.

Protected-profile peer policy, key epochs, replay state, revocation and anti-downgrade checks are enforced at the protected admission boundary. They do not alter the semantics or byte layout of bare RP13 v1. A peer explicitly provisioned to require the protected profile must reject a raw legacy frame from that peer; there is no silent fallback to v1. Profile selection must be explicit and must not be inferred from payload length.

## Cross-component conformance

This RP13 repository owns the unified engine, the 13-byte codec, shared state admission, the LSI service dispatcher, the Phase 1 L-Web server, and the vendored R-LINK source. CI checks the vendored Phonecian Ed25519 trust-root crate and vendored Hark Codex profile registry. R-LINK collector routes still need to be mounted into the single L-Web server. The MNP semantic adapter and resource reverse-pointer projection are being integrated and tested in this repository; any separate MNP daemon or transport remains a future component and MUST be vendored or pinned here, reviewed, and tested by this repository's CI before use. No external repository is an active project dependency.

Shared vectors must identify the exact protocol and profile. Base RP13 vectors test the unchanged 13-byte core. Protected-profile vectors test the explicit protected admission path. Cross-component tests must not merge divergent source histories or treat a passing unit test as physical-link verification.

## Security posture

A bare RP13 v1 frame remains plaintext and unauthenticated. The Phase 1 server currently authenticates the RP13 frame through the existing RPJ/1 per-node HMAC envelope; the Phonecian Ed25519 signature protects the returned resource manifest. These are distinct operations and do not make the bare RP13 frame intrinsically authenticated. Physical-link and field validation remain outstanding.
