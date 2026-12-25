---
title: "RP-13 and LWeb13: A 13-Octet Reverse-Pointer Protocol for Low-Rate Mesh Radio"
docname: draft-kinney-rp13-lweb-00
category: exp
date: 2026-12-17
author: "A. Kinney (Venice Mesh)"
---

# RP-13 and LWeb13: A 13-Octet Reverse-Pointer Protocol for Low-Rate Mesh Radio

    RP13 Project                                                   A. Kinney
    Project editorial draft                                      Venice Mesh
    Status: Experimental                                      17 December 2026
    Revision: -00 (no expiry; not submitted to the IETF)

                 RP-13 and LWeb13: A 13-Octet Reverse-Pointer
                     Protocol for Low-Rate Mesh Radio
                       draft-kinney-rp13-lweb-00

## Abstract

RP-13 is a protocol for very low-rate, lossy links such as LoRa mesh radio, acoustic
modems and amateur packet channels. Every frame is exactly 13 octets. Frames carry
compact references and small state changes, not documents: the receiver resolves
templates, labels and dictionaries locally, so a "page" (LWeb13) can be opened, patched
and acted on with a handful of frames. Receivers admit a frame into local state only
after three deterministic gates (identity, prerequisites, lease), and every frame
produces one of seven named outcomes, which makes independent implementations testable
against shared vectors. This document specifies the version-1 wire format, the receiver
admission rules, transport bindings, and conformance vectors. Version 1 is plaintext and
unauthenticated by design.

## Status of This Memo

This is a project-maintained editorial draft formatted in the style of an IETF
Internet-Draft. It has not been submitted to the IETF, is not an IETF publication, and
carries no IETF endorsement. It is a work in progress and is not a normative authority.
RFC0001-DRAFT remains the project's normative authority until this editorial draft is
reconciled and separately approved.

This -00 revision is an editorial restatement of the project's normative authority,
RFC0001-DRAFT (Section 13 change class: Editorial). It introduces no wire behavior that
RFC0001-DRAFT does not define. Where the two differ, RFC0001-DRAFT governs until this
draft is reconciled.

## Copyright Notice

Copyright (c) 2026 by the author. All rights reserved.

## Table of Contents

1. Introduction
2. Conventions and Terminology
3. The Universal Frame
4. Opcodes
5. Anchor Table and Table Hash
6. Receiver Admission (Normative)
7. Transport Bindings
8. Conformance
9. Implementation Status
10. Security Considerations
11. Privacy Considerations
12. IANA Considerations
13. References
Appendix A. Test Vectors
Appendix B. Proposed Profiles (Not Part of the v1 Contract)
Appendix C. Change Control

## 1. Introduction

Low-power wide-area radio gives kilometres of range at the cost of a few hundred bits
per second and strict airtime limits. General-purpose protocols spend most of that budget
on headers, handshakes and retransmission. RP-13 takes the opposite approach:

- Every frame is exactly 13 octets: one header octet and a 12-octet body.
- Frames are references. Content that both ends already hold (map anchors, page
  templates, dictionaries) is never sent; frames point into it.
- A receiver keeps protected local state (peer table, anchor table, framebuffer, page
  directory) and changes it only through the admission pipeline in Section 6.
- There are no handshakes, acknowledgements or sessions in v1. Loss is expected; state
  is re-established by beacons and leases rather than retransmission.

LWeb13 is the page layer of RP-13 (opcodes 0x20 to 0x2F). A node opens a page from a
locally installed template, patches named slots with values of at most 8 or 9 octets,
and receives button actions. Pages render as text, never HTML.

### 1.1 Goals

1. Fit one frame into a single small radio packet on any supported link.
2. Make receivers deterministic: the same frames at the same times produce the same
   state and the same outcomes in every conforming implementation.
3. Fail closed: a frame that is malformed, ambiguous, out of bounds or stale is dropped
   with a named reason and never mutates state.

### 1.2 Non-Goals

Confidentiality, authentication, integrity beyond accidental-error detection, reliable
delivery, and bulk transfer are out of scope for v1. A separate encrypted profile
(RP-13E, version bits 01) is reserved and is not specified here.

## 2. Conventions and Terminology

The key words "MUST", "MUST NOT", "REQUIRED", "SHALL", "SHALL NOT", "SHOULD", "SHOULD
NOT", "RECOMMENDED", "NOT RECOMMENDED", "MAY", and "OPTIONAL" in this document are to be
interpreted as described in BCP 14 [RFC2119] [RFC8174] when, and only when, they appear
in all capitals, as shown here.

- Frame: exactly 13 octets, as defined in Section 3.
- Node ID: a 16-bit protocol identifier, 0x0001 to 0xFFFE. 0x0000 and 0xFFFF are
  reserved. A node ID is not a cryptographic identity.
- Lease: a time-bounded record in receiver state (peer or page) that expires unless
  renewed.
- Peer context: the sender binding a transport supplies for frames that carry no node ID.
- Template: a locally installed page definition listing valid slot IDs and action IDs.

All multi-octet integers are big-endian (network byte order). Signed integers are two's
complement.

## 3. The Universal Frame

```
 0                   1
 0 1 2 3 4 5 6 7 8 9 0 1 ...                            ... octet 12
+-+-+-+-+-+-+-+-+---------------------------------------------+
|Ver|  Opcode   |             Body (12 octets)                |
+-+-+-+-+-+-+-+-+---------------------------------------------+
```

- Ver (bits 7..6 of octet 0): 00 = v1 plaintext. 01 is reserved for RP-13E. 10 and 11 are
  reserved.
- Opcode (bits 5..0): 0x00 to 0x3F. Ranges: 0x00-0x0F core and discovery; 0x10-0x1F
  spatial and scanline; 0x20-0x2F LWeb13; 0x30-0x3F experimental and local.

A v1 receiver MUST silently discard (outcome DROP_MALFORMED) any frame whose length is not
13, whose version is not 00, or whose opcode is not assigned in Section 4. A v1 sender
MUST emit only version 00.

## 4. Opcodes

Offsets below are octet positions in the 13-octet frame (octet 0 is the header).

### 4.1 0x01 HELLO_BEACON

| Octets | Field | Type | Notes |
|---|---|---|---|
| 1-2 | node_id | u16 | 0x0001..0xFFFE |
| 3-4 | caps_mask | u16 | GPS=0x0001, TABLE=0x0002, FAX=0x0004, WEB=0x0008, RELAY=0x0010 |
| 5-8 | table_hash | u32 | CRC-32 of the sender's anchor table (Section 5), or 0 |
| 9-12 | uptime_s | u32 | seconds |

Creates or renews the sender's peer lease.

### 4.2 0x10 KEYFRAME_GPS

| Octets | Field | Type | Notes |
|---|---|---|---|
| 1-2 | node_id | u16 | |
| 3-6 | lat_e7 | i32 | WGS84 degrees x 10^7, -900000000..900000000 |
| 7-10 | lon_e7 | i32 | -1800000000..1800000000 |
| 11-12 | tick | u16 | |

A frame with coordinates outside range is malformed.

### 4.3 0x11 TABLE_PTR

| Octets | Field | Type | Notes |
|---|---|---|---|
| 1-2 | anchor_idx | u16 | index into the anchor table |
| 3-4 | dx | i16 | longitude delta, 1e-7 degree units |
| 5-6 | dy | i16 | latitude delta, 1e-7 degree units |
| 7-8 | state_id | u16 | |
| 9-12 | aux | 4 octets | |

Carries no node ID; requires peer context.

### 4.4 0x12 FAX_DELTA

| Octets | Field | Type | Notes |
|---|---|---|---|
| 1-2 | row_y | u16 | 0..FB_HEIGHT-1 (FB_HEIGHT = 60) |
| 3-12 | xor_mask | 10 octets | 80 pixels, most significant bit first |

XORed into the bound peer's 80x60 1-bit framebuffer (600 octets). Loss desynchronizes the
framebuffer; a resynchronization method is required (see Appendix B.3).

### 4.5 0x20 WEB_OPEN

| Octets | Field | Type | Notes |
|---|---|---|---|
| 1 | page_id | u8 | 1..255 |
| 2 | tpl_id | u8 | locally installed template |
| 3-4 | node_id | u16 | origin host |
| 5 | theme | u8 | |
| 6 | flags | u8 | |
| 7-12 | slug_short | 6 octets | zero-padded ASCII route key |

Creates or renews the (node_id, page_id) directory lease. The slug is a local key, not a URL.

### 4.6 0x21 WEB_PATCH (legacy)

| Octets | Field | Type |
|---|---|---|
| 1 | page_id | u8 |
| 2 | slot_id | u8 |
| 3 | chunk_idx | u8 |
| 4-12 | utf8_bytes | 9 octets |

Carries no node ID; applies only when exactly one active host has page_id. A bounded slot
value, not a chat channel. Does not renew the page lease.

### 4.7 0x22 WEB_ACTION

| Octets | Field | Type | Notes |
|---|---|---|---|
| 1 | page_id | u8 | |
| 2 | btn_id | u8 | 1..255, registered by the template |
| 3-4 | sender_id | u16 | 0x0001..0xFFFE |
| 5-12 | arg_bytes | 8 octets | opaque; MUST NOT be executed |

Does not renew the page lease.

### 4.8 0x23 WEB_PATCH_EX

| Octets | Field | Type | Notes |
|---|---|---|---|
| 1-2 | node_id | u16 | host |
| 3 | page_id | u8 | 1..255 |
| 4 | slot_id | u8 | 1..255 |
| 5-12 | value | 8 octets | zero-padded UTF-8 or a local dictionary token |

Targets exactly (node_id, page_id, slot_id). There is no chunk index or reassembly:
receivers MUST NOT concatenate repeated updates into one value. MAY renew an existing page
lease; MUST NOT create one.

## 5. Anchor Table and Table Hash

The anchor table is a sequence of 8-octet records: lat_e7 (i32) then lon_e7 (i32), in
canonical order. table_hash is CRC-32/ISO-HDLC (reflected polynomial 0xEDB88320, initial
and final XOR 0xFFFFFFFF) over the raw table octets. CRC-32 detects accidental mismatch;
it is not authentication. A receiver MUST NOT apply TABLE_PTR for a peer whose advertised
table_hash is 0 or differs from the local hash.

## 6. Receiver Admission (Normative)

Receiver state (peer table, anchor table, framebuffers, page directory) is protected. A
frame MAY mutate state only after passing frame validation (Section 3) and three gates in
order.

### 6.1 Gate 1: Identity and Attribution

- Reserved node IDs (0x0000, 0xFFFF) MUST be rejected wherever a node identity is
  carried, including WEB_ACTION sender_id.
- HELLO, KEYFRAME, WEB_OPEN and WEB_PATCH_EX bind to their inline node_id.
- WEB_PATCH passes only when exactly one non-expired directory record has its page_id.
- TABLE_PTR and FAX_DELTA pass only with an unambiguous, active peer context.

### 6.2 Gate 2: Prerequisites and Bounds

- TABLE_PTR: the bound peer has an active HELLO lease with a table_hash equal to the
  local hash and not 0, and anchor_idx < number of anchors.
- FAX_DELTA: row_y < FB_HEIGHT and an active framebuffer baseline exists for the peer.
- LWeb opcodes: page_id != 0; slot_id != 0 for patches; btn_id != 0 for actions; the page's
  template is installed and registers the slot or action.

### 6.3 Gate 3: Leases

- HELLO, KEYFRAME and WEB_OPEN create or renew their lease (RECOMMENDED: 45,000 ms for
  peers, 60,000 ms for pages).
- Deltas (TABLE_PTR, FAX_DELTA, WEB_PATCH) MUST NOT create records and MUST be rejected
  if the target lease expired.
- WEB_ACTION resolves exactly one active page; an absent or expired page yields
  DROP_EXPIRED_LEASE; several owners yield DROP_AMBIGUOUS_HOST.
- Receivers MUST purge expired leases before counting hosts, serving a directory or
  rendering.

### 6.4 Outcomes

Every processed frame SHOULD be classified as exactly one of:

| Outcome | Meaning | Mutates state |
|---|---|---|
| APPLIED | passed validation and all gates | yes |
| DROP_MALFORMED | bad length, version or opcode; invalid field | no |
| DROP_BAD_ID | reserved node or sender ID; zero page, slot or button | no |
| DROP_AMBIGUOUS_HOST | no unique host or peer binding | no |
| DROP_PREREQ_MISMATCH | missing hash, baseline, page, template, slot or action | no |
| DROP_OUT_OF_BOUNDS | anchor_idx or row_y out of range | no |
| DROP_EXPIRED_LEASE | target lease expired before arrival | no |

## 7. Transport Bindings

- UDP: one frame per datagram. Port 9150 is used for demonstrations; no port is
  assigned (Section 12).
- WebSocket [RFC6455]: one binary message per frame.
- Serial: a byte stream; framing and resynchronization MUST be specified by the binding.
- LoRa: one frame per packet where the modem allows it. Operators MUST verify regional
  frequency, power, dwell and duty-cycle rules; example PHY profiles are not compliance
  claims.
- Encapsulation: a frame MAY be carried unchanged inside another link's payload
  (Appendix B.1). The carrier MUST NOT alter the 13 octets.

A binding that cannot identify a sender MUST document how peer context is established
before TABLE_PTR or FAX_DELTA can be admitted.

## 8. Conformance

An implementation conforms when it (1) encodes and decodes every vector in Appendix A
octet for octet, (2) rejects every malformed vector, and (3) produces the listed outcome
for every step of the admission sequence. Passing software vectors does not certify radio
compliance or physical interoperability.

## 9. Implementation Status

(Per RFC 7942; to be removed before publication.)

| Implementation | Language | Coverage | Result on Appendix A |
|---|---|---|---|
| RP13 reference receiver (rp13_codec, rp13_state_engine) | Python | full v1 | 26 of 26 |
| RP13 rp13_state_engine.js, and Canoe's vendored copy | JavaScript | full v1 | 26 of 26 (each) |
| Ghost hub v3 | Python | carries frames unchanged; admits via the reference engine | 9 end-to-end tests |
| Canoe Bell and RP-13 TV pages | JavaScript | application profiles (Appendix B) | 7 + 7 tests |

The current Python and JavaScript engines both create a blank 600-octet
framebuffer baseline on the first HELLO that advertises CAP_FAX. Repeated CAP_FAX HELLOs
preserve the existing framebuffer; a HELLO without CAP_FAX or peer lease expiry removes
it. The conformance sequence exercises this lifecycle directly and does not call the
explicit baseline-install API after HELLO. RFC0001 Section 10.1 now states this existing
behavior. This is an editorial clarification and introduces no wire-format change.

No implementation has yet exchanged frames over a physical radio link.

## 10. Security Considerations

RP-13 v1 is plaintext and unauthenticated, and has no integrity protection beyond the
transport's own checks, no replay protection and no confirmation of delivery. Anyone in
radio range can read every frame and can forge any frame, including HELLO beacons that
claim another node's ID. Consequences and required mitigations:

- Implementations MUST NOT carry secrets, credentials, or precise personal location in v1
  frames. Deployments SHOULD coarsen personal positions (for example, to about 1 km).
- WEB_ACTION arguments and patch values are untrusted data. They MUST be rendered as text
  and MUST NOT be executed, evaluated, or mapped to privileged operations without an
  authenticated layer.
- Node IDs are not identity. Collision and spoofing are expected; anything that needs
  identity MUST use an authenticated envelope (for example, an encrypted carrier or the
  reserved RP-13E profile).
- Leases bound the effect of flooding, but a forged WEB_OPEN can still claim a page.
  Receivers SHOULD rate-limit per link and SHOULD expose outcomes for diagnosis.
- Gateways that bridge RP-13 to IP networks MUST bind to private interfaces by default,
  MUST gate transmission behind explicit local authorization, and MUST NOT expose the
  radio to the open Internet.
- Transmitting is regulated. Software MUST keep transmit permission a separate local
  policy decision from receive.

## 11. Privacy Considerations

KEYFRAME_GPS and TABLE_PTR reveal location by design. HELLO uptime and caps reveal device
behaviour. Receivers that log or republish frames (maps, directories) SHOULD treat
third-party nodes as receive-only, round personal device positions, and avoid naming
individuals.

## 12. IANA Considerations

This document has no IANA actions. If the protocol advances, a registry for RP-13 opcodes
(with the ranges in Section 3, policy: Specification Required) and a UDP port assignment
would be requested in a later revision.

## 13. References

### 13.1 Normative References

- [RFC2119] Bradner, S., "Key words for use in RFCs to Indicate Requirement Levels",
  BCP 14, RFC 2119, March 1997.
- [RFC8174] Leiba, B., "Ambiguity of Uppercase vs Lowercase in RFC 2119 Key Words",
  BCP 14, RFC 8174, May 2017.
- [RFC0001-DRAFT] RP-13 Authors, "RP-13 & LWeb13 Unified Wire Contract", project
  document, abbotkinney/RP13.

### 13.2 Informative References

- [RFC6455] Fette, I. and A. Melnikov, "The WebSocket Protocol", RFC 6455, December 2011.
- [RFC7942] Sheffer, Y. and A. Farrel, "Improving Awareness of Running Code: The
  Implementation Status Section", BCP 205, RFC 7942, July 2016.
- [SEMTECH-AN1200.13] Semtech, "LoRa Modem Designer's Guide", AN1200.13.

## Appendix A. Test Vectors

Generated by gen_vectors.py from the reference codec and engine; machine-readable copy in
vectors.json; check_vectors_js.mjs replays them through the JavaScript engine. Frames
are hex.

### A.1 Encoding

| Opcode | Frame |
|---|---|
| HELLO | `011234000cdeadbeef00000e10` |
| KEYFRAME | `1012341441b310b962fd280007` |
| TABLE_PTR | `1100000078ffd3000301020304` |
| FAX_DELTA | `12000580000000000000000001` |
| WEB_OPEN | `2001b11234000042454c4c0000` |
| WEB_PATCH | `21010100686900000000000000` |
| WEB_ACTION | `22010100644d4631525835002a` |
| WEB_PATCH_EX | `231234010156656e6963650000` |

### A.2 Frames that MUST be rejected (DROP_MALFORMED)

| Case | Frame |
|---|---|
| short frame (12 bytes) | `000000000000000000000000` |
| version 1 header | `41000000000000000000000000` |
| unknown opcode 0x3F | `3f000000000000000000000000` |
| KEYFRAME latitude out of range | `10123435a4e901000000000000` |
| WEB_OPEN slug not ASCII | `2001b112340000ffffffffffff` |

### A.3 Admission sequence

Receiver: one anchor (33.9850000, -118.4695000); template 0xB1 registers slot 1 and button
1; leases 45,000 ms (peer) and 60,000 ms (page). Peer is the link-layer sender binding
("-" = none). At step 9, HELLO advertises CAP_FAX and the receiver installs the blank 600-octet baseline for 0x2222.

| Step | t (ms) | Peer | Frame | Event | Outcome |
|---|---|---|---|---|---|
| 1 | 0 | - | `23123401016561726c79000000` | WEB_PATCH_EX before its page exists | DROP_PREREQ_MISMATCH |
| 2 | 0 | - | `20015512340000580000000000` | WEB_OPEN with an unknown template | DROP_PREREQ_MISMATCH |
| 3 | 0 | - | `2001b11234000042454c4c0000` | WEB_OPEN page 1, template 0xB1 | APPLIED |
| 4 | 10 | - | `231234010156656e6963650000` | WEB_PATCH_EX slot 1 | APPLIED |
| 5 | 20 | - | `23123401097800000000000000` | WEB_PATCH_EX slot 9 (not in template) | DROP_PREREQ_MISMATCH |
| 6 | 30 | - | `2201010064676f000000000000` | WEB_ACTION button 1 from node 100 | APPLIED |
| 7 | 30 | - | `2201010000676f000000000000` | WEB_ACTION sender 0 (reserved) | DROP_BAD_ID |
| 8 | 40 | 0x2222 | `12000000000000000000000000` | FAX_DELTA from a peer never heard | DROP_AMBIGUOUS_HOST |
| 9 | 50 | - | `01222200040000000000000001` | HELLO node 0x2222, FAX capable | APPLIED |
| 10 | 60 | 0x2222 | `120000ff000000000000000000` | FAX_DELTA row 0 bound to 0x2222 | APPLIED |
| 11 | 70 | 0x2222 | `12003c00000000000000000000` | FAX_DELTA row 60 (out of bounds) | DROP_OUT_OF_BOUNDS |
| 12 | 60100 | - | `23123401016c61746500000000` | WEB_PATCH_EX after the 60 s page lease | DROP_EXPIRED_LEASE |

### A.4 Sigil (Appendix B.2)

The UTF-8 string "Venice Beach mesh says hi. Sigils all the way down." has the sigil
NWBRH7.

## Appendix B. Proposed Profiles (Not Part of the v1 Contract)

These profiles use only existing v1 frames with unchanged meaning. Under RFC0001 Section
13.2, each is a compatible extension and still needs its own change proposal, vectors and
compatibility statement before adoption. They are recorded here so implementers can
review them.

### B.1 Ghost Envelope

An RP-13 frame rides unchanged as the payload of a Ghost-SDR frame with flag 0x20
(FLAG_RP13). Ghost supplies TTL, deduplication and relay; RP-13 supplies meaning. Carriers
validate the 13 octets with the reference codec on ingress and egress and never relay a
payload that fails. Old Ghost hubs relay the frame as opaque data; old RP-13 receivers see
only plain RP-13 frames from local clients.

### B.2 Bell (Content by Sigil)

A sigil is the first 30 bits of SHA-256 over content, written as 6 Crockford base32
characters. It fits the 6-octet WEB_OPEN slug. Beacon: HELLO plus WEB_OPEN(page 1,
template 0xB1, slug "BELL"). Ring: WEB_ACTION(page 1, button 1, arg = sigil(6) ||
nonce(2)). Answer: WEB_OPEN(page P = 2 + nonce mod 253, template 0xB2, slug = sigil),
then WEB_PATCH_EX slot 1 = "HAVE" followed by the content length in decimal (for example "HAVE51"), or "NONE", then slots 2.. carrying 6 content octets
each (base64url, 8 characters). The asker verifies the returned octets against the sigil.
Outcomes: HAVE, NONE, or SILENT (a beaconing node did not answer). One page holds up to
1,518 octets; larger content uses a manifest ("constellation") of part sigils. A 30-bit
sigil is a locator, not a security hash: collisions are feasible for an attacker, so
verified bytes prove consistency, not authenticity.

### B.3 RP-13 TV (FAX_DELTA video)

A broadcaster sends HELLO with CAP_FAX and carries a stream epoch in uptime_s. Version 1
does not reset an existing framebuffer on a repeated HELLO. A future profile-defined
epoch reset would require an explicit state transition and a corresponding RFC change.
After that profile-defined reset, the broadcaster would repaint every non-blank row, so
late joiners could lock on within one refresh. Between refreshes only changed rows travel.
Because FAX_DELTA has no sender field, one broadcaster per link; deltas bind to the most
recent FAX HELLO on the link. At SF7 and 250 kHz a 26-octet enveloped frame takes about
30 ms on air, so live video exceeds LoRa duty cycles; over radio this profile is
slow-scan.

## Appendix C. Change Control

This draft follows RFC0001-DRAFT Section 13. Open items for the next revision:

1. Keep the CAP_FAX baseline lifecycle covered by shared vectors; any future change to that lifecycle MUST update RFC0001 first.
2. File change proposals for Appendix B.1 to B.3, or drop them.
3. Specify the serial binding's framing.
4. Record the first physical radio interoperability test.
