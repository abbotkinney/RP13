# Project Philosophy & Adoption Guide

## The web that works when the network doesn't

RP-13 / LWeb13 is a reverse-pointer interaction system for constrained, intermittent, and offline networks. Nodes exchange compact references and bounded state changes. They do not exchange chat transcripts or page-sized documents. A receiver expands references using local tables, templates, and dictionaries.

**The web should fit in 13 bytes on the wire and expand locally.**

Gateways may do expensive work. Endpoints should remain small, predictable, and inexpensive.

## The non-negotiable core

1. **Fixed v1 frame:** every RP-13 v1 frame is exactly 13 octets, with version 00 in byte 0.
2. **Reverse pointers, not messages:** transmit identifiers, pointers, actions, and bounded state deltas; resolve meaning locally.
3. **Precompiled knowledge:** anchors, templates, slot definitions, and atom dictionaries are prepared before constrained operation.
4. **Three-gate admission:** validate identity/attribution, prerequisites/bounds, and leases before mutating state.
5. **Shared conformance:** implementations prove compatibility against the RFC and shared vectors.
6. **Transport independence:** serial, UDP, audio FSK, LoRa, and other transports carry the same RP-13 frames. Transport framing is specified separately.

## Architecture

```text
External services / Internet
          |
     Gateway translator
     (APIs, parsing, caching)
          |
     13-byte RP-13 frames
          |
  +-------+---------+----------+
  |                 |          |
 Serial           Audio      LoRa
  |                 |          |
  +-------- Endpoints --------+
          |
 Local templates + atoms + anchors
          |
    Interactive local UI
```

The gateway is an adapter, not the protocol. A transport is a carrier, not a new application protocol. The endpoint resolves locally and applies only admitted state changes.

## Roles in the ecosystem

- **Node builders:** implement the smallest correct receiver/transmitter for a constrained device.
- **Gateway builders:** connect local actions to external services and translate results back into bounded patches.
- **Template authors:** define local pages, actions, slots, and optional atom encodings.
- **Transport builders:** carry byte-exact RP-13 frames over serial, audio, LoRa, UDP, or other links.
- **Conformance maintainers:** keep RFC, vectors, and implementations aligned.

## Engineering rules

- Keep the normative protocol in RFC0001-DRAFT.md; this guide does not amend it.
- Keep the v1 frame at 13 octets. Do not smuggle transport metadata into its payload.
- Do not invent fragmentation or reassembly for WEB_PATCH_EX.
- Atom encoding is opt-in through a matching local template profile and dictionary version.
- No unbounded parsing, dynamic code execution, or implicit HTML interpretation on constrained endpoints.
- Prefer fixed buffers and bounded work in embedded implementations. Zero-heap is a target where practical, not a claim about every current implementation.
- Do not claim zero-branch, constant-time, or zero-parser without implementation- and target-specific evidence.
- v1 is plaintext and unauthenticated. Never put secrets or sensitive data in v1 frames.

## Adoption path

1. **Serial first:** demonstrate one local template slot changing through a framed serial link.
2. **UDP / WebSocket:** reuse the exact same 13-byte application frames.
3. **Audio FSK:** add a modem that transports the same frames; keep modem framing and error detection outside the RP-13 wire contract.
4. **LoRa:** carry frames where the selected radio and regional operating rules permit; measure airtime and test real hardware.
5. **Interoperability:** publish vectors, small reference runtimes, and reproducible tests before adding optional features.

## First hello-world

A sender emits WEB_OPEN for a known local template, then WEB_PATCH_EX targeting a registered slot. A receiver validates the frame, resolves the local template, and updates that slot. The demo should work without an Internet connection and should be understandable with two serial endpoints or a serial loopback.

## What this project is not

RP-13 is not a replacement for the global Internet, a general-purpose text-messaging protocol, or a promise that all transports have identical reliability. It is a compact interaction substrate that lets local interfaces and shared state continue to work when conventional connectivity is absent.
