# RP13 Compatibility Boundary with RP13E and R-LINK

**Status:** documentation-only integration boundary. No RP13 wire changes.

## RP13 remains the smallest legacy format

RP13 remains exactly the existing 13-byte Reverse-Pointer frame. Its current opcode/mode meanings, byte offsets, anchor tables, dictionary semantics and generated assets remain owned by this repository and its SPEC.md.

RP13 v1 does not provide native authentication, encryption, integrity protection, replay defense, acknowledgement or retransmission. A node ID in the frame is not cryptographic identity. Do not use raw RP13 over an untrusted/shared network for privileged or sensitive operations.

## R-LINK integration

R-LINK consumes RP13 frames through a compatibility adapter. It may:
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
- claim RP13 v1 is authenticated because it is carried by an R-LINK process.

## RP13E boundary

RP13E is a separate repository/profile. RP13E may wrap an unchanged RP13-format inner frame with a separately versioned security envelope. RP13E peer policy, key tables, replay state and anti-downgrade rules do not become RP13 v1 requirements.

A peer explicitly provisioned to require RP13E must reject a raw legacy frame from that peer at the RP13E admission boundary. This policy must not be implemented by changing the RP13 v1 frame itself.

## Cross-repository conformance

Shared vectors must identify the exact protocol and profile. RP13 CI remains responsible for its own 13-byte codec and receiver tests. RP13E CI owns RP13E wrapper, authentication, replay, policy and adapter tests. An umbrella check may compare explicitly shared vectors but must not merge protocol source trees or generated headers.

## Security posture

RP13 remains useful for compact pointer-based exchange in trusted labs or when protected by an independently authenticated transport. Semi-public enrollment, untrusted relay and privileged worker execution require a stronger authenticated profile outside this 13-byte legacy frame.
