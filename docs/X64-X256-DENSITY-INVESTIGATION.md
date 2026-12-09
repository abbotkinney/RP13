# RP-13 / RP-13E Density Investigation: x64 and x256

**Status:** experimental research note; not a wire-contract amendment.  
**Branch:** `research/x64-x256-density`  
**RP-13 base:** `lweb13-v1-open-join` at `7d12aba1c44e8c7b43d733e11bb6c214a80740dd` (2026-12-09 00:49:01Z).  
**Authority:** `RFC0001-DRAFT.md` remains the RP-13 v1 wire authority.  
**Separation:** RP-13 v1 remains a 13-octet, version-00 protocol. RP-13E v2 work belongs in the separate `abbotkinney/rp13e` repository and its matching research branch.

## 1. Why this branch exists

This branch collects the newest RP-13 density findings and the proposed RP-13E x256 extension in one investigation topic while preserving the two repositories and their wire contracts independently.

The RP-13 v1 baseline branch `main` is deliberately not advanced by this experiment. The post-discovery RP-13 line is `lweb13-v1-open-join`; this research branch starts from that line because it contains the latest checked-in v1 atom-bundle implementation and tests. Ordinary Git ancestry remains intact; the pre-discovery `main` branch is not merged into this research branch as a second, competing implementation.

## 2. What is already present in RP-13 v1

The checked-in `atom_dictionary.py` on the base branch contains both encodings:

### Existing atom-sentinel-v1

The eight-byte `0x23 WEB_PATCH_EX` value is:

| Payload byte | Meaning |
|---|---|
| 0 | `0xFF` sentinel |
| 1 | dictionary version |
| 2..3 | atom ID 0, u16 big-endian |
| 4..5 | atom ID 1, u16 big-endian |
| 6..7 | atom ID 2, u16 big-endian |

This preserves three 16-bit IDs (up to 65,534 IDs in the dictionary's current implementation, with zero reserved for padding). It is the compatibility baseline.

### Implemented atom-bundle-64x-v1 candidate

The checked-in Python encoder/decoder defines the eight-byte value as:

| Payload byte / bits | Meaning |
|---|---|
| 0 | `0xFF` sentinel |
| 1 | dictionary version (minimum version 2) |
| 2..7, bits 47..42 | `variant_64`, 6 bits, values 0..63 |
| 2..7, bits 41..28 | atom ID 0, 14 bits |
| 2..7, bits 27..14 | atom ID 1, 14 bits |
| 2..7, bits 13..0 | atom ID 2, 14 bits |

The 48 packed bits are exactly `6 + 3*14 = 48`. Atom ID zero is canonical trailing padding; the first atom must be nonzero. The implementation rejects noncanonical padding, unknown IDs, mismatched/too-old dictionary versions, and dictionaries larger than 16,383 entries for this profile.

The implementation also provides all-or-nothing local expansion with a maximum of 16 staged slot updates and a 63 UTF-8-byte limit per value. Profile selection is explicit; the state-engine tests check that ordinary UTF-8 and other atom slots do not auto-detect this encoding.

**Evidence already in the tree:** `tests/test_atom_bundle_64x.py`, `tests/test_atom_bundle_64x_state.py`, `tests-js/rp13_atoms.test.mjs`, `tests-js/state_engine.test.mjs`, and the implementation in `atom_dictionary.py` / `rp13_state_engine.py`.

**Important distinction:** this is a checked-in candidate implementation and test suite, not proof of cross-runtime or radio interoperability. Tests still need to be run on this branch and the results recorded. The existing `DENSITY_DISCOVERY.md` predates or conflicts with some of this later code: it describes 64x as not implemented. This note supersedes that *status snapshot only* by recording the current source inventory; it does not supersede the RFC or establish normative status.

## 3. What “2x” and “64x” do and do not mean

- The 64x value is a 64-way **local expansion selector**. It does not increase the 13-byte frame, radio bitrate, or transmitted payload bytes.
- It spends 6 of the 48 packed bits on the variant and reduces each of the three atom IDs from 16 to 14 bits. The trade-off is explicit and must be part of the selected local profile.
- A phrase atom may map to multiple local state effects, but the claimed “2x useful-state density” is not yet a measured protocol-wide result. It needs a defined baseline, a corpus, and a reproducible comparison.
- “Up to 16 slots” is a configured local expansion bound, not a guarantee that every selector produces 16 effects.

The earlier `DENSITY_DISCOVERY.md` correctly warns that local expansion is not a physical bitrate increase. Its remaining evidence requirements—captured real frames, assets, profile declarations, receiver version, before/after state, and reproducible measurements—still apply.

## 4. RP-13E x256 proposal (not implemented here)

The companion RP-13E research branch explores a separate proposed layout:

- Keep the RP-13E v2 outer envelope and 13-byte inner frame unchanged in length.
- In a template-selected authenticated bundle profile, reserve inner payload byte 5 as the `0xFF` sentinel.
- Use the remaining seven bytes (56 bits) as an 8-bit `variant_256` plus three 16-bit atom IDs: `8 + 3*16 = 56`.
- Bind the exact local table/dictionary fingerprints and profile/context identifiers into Gate 0 authentication so a receiver cannot accept a frame under mismatched local assets.
- Do not infer this profile from the sentinel or arbitrary payload bits. It must be selected by a locally provisioned, authenticated schema.

This is a proposal only. The current RP-13E repository does not yet contain a complete normative 19-byte envelope specification, a defined BLAKE2s-24 MAC transcript, a key derivation/nonce construction, a complete anti-replay contract, or an x256 encoder/decoder. The existing RP-13E docs describe a 19-byte envelope conceptually and a peer-table design, but explicitly leave runtime implementation and conformance pending.

**Critical dependency:** table-bound authentication does not automatically “free” the dictionary-version byte. The protocol must specify exactly which fingerprints and versions are authenticated, how the receiver selects the expected local dictionary, how key rotation and table updates work, and what fails when any binding differs. Only then can the byte be reassigned without ambiguity or downgrade risk.

## 5. Related ideas recorded for later verification

These are independent research items, not assumed features of either wire contract:

1. **Context selector:** a proposed 5-bit outer-header selector could choose among 32 local expansion contexts. RP-13E must first define the outer-header bit allocation and authenticate the selector. RP-13 v1 has no such outer header.
2. **Authenticated reverse capabilities:** peer identity may select a local opcode/template/action policy. The complete sender ID and policy must be checked; a hash bucket is never an identity.
3. **256-entry dispatch table:** direct indexing by the complete 8-bit version/opcode byte is possible as an implementation optimization. It does not change protocol semantics and needs invalid-entry tests.
4. **4x4 burst interleaving:** a compile-time Latin-square permutation may spread a 16-cell update across transmission order. The exact permutation, inverse, and burst-loss tests are not yet specified here.
5. **Transport adapters:** 13-byte and proposed 19-byte frames may be carried by UDP, LoRa, serial, or audio FSK only when each adapter defines framing, synchronization, integrity/error handling, MTU/airtime constraints, and loss behavior. No physical transport interoperability is implied by a byte-array demo.

## 6. Required verification plan

### RP-13 v1 x64
- Run Python unit tests for atom encoding, profile selection, atomic rollback, malformed padding, dictionary bounds, and UTF-8 byte limits.
- Run JavaScript atom and state-engine tests against the same byte vectors.
- Add shared vectors consumed by Python and JS, including boundary variants 0 and 63, atom IDs 1 and 16,383, zero padding, unknown IDs, dictionary mismatch, and all malformed permutations.
- Add a reference table fixture that maps selected variants to deterministic expansions and tests 0, 1, and 16 output slots.
- Compile/run the C implementation if/when the corresponding x64 decoder exists; do not mark C or ESP32 as passing without it.
- Record test commands, toolchain versions, output, and commit SHA.

### RP-13E x256
- First publish a complete 19-byte envelope and cryptographic transcript specification.
- Define the exact 8-byte inner `0x23` profile layout and schema-selection key.
- Specify authenticated table/dictionary/profile fingerprints, key epochs, counter/replay handling, anti-downgrade, and failure codes.
- Implement independent Python and C reference encoders/decoders before claiming the layout works.
- Add vectors for all 256 variants, three full 16-bit atom IDs, invalid selectors, mismatched tables/dictionaries, stale counters, modified tags, key rotation, and downgrade attempts.
- Test that a failed MAC or prerequisite check causes zero state mutation.

### Cross-version isolation
- Keep v1 frames at exactly 13 bytes and version 00.
- Keep v2 envelope at exactly 19 bytes and version 01 only after its full contract is specified.
- Never apply RP-13E authentication, outer-header context, or x256 assumptions to RP-13 v1.
- Shared semantic fixtures must declare their protocol version/profile and be tested independently in each repository.

## 7. What is needed to complete this branch

1. The exact raw 13-byte frame(s) that produced the original “glitch”, plus before/after receiver state.
2. The exact RP-13 dictionary, template, profile manifest, and expansion table used for those frames.
3. The original RP-13E 19-byte envelope layout and cryptographic transcript, if already decided elsewhere.
4. A decision whether x256 is specifically `0x23 WEB_PATCH_EX` only or a more general authenticated local-bundle profile.
5. A reference definition for variant-to-slot expansion and a fixed test corpus.
6. Permission/availability to run the repo's Python, Node, C, and ESP32 build/test pipelines; no test is marked PASS solely because a source file exists.

## 8. Status summary

| Item | Current status |
|---|---|
| RP-13 v1 13-byte base frame | Existing RFC contract |
| RP-13 atom-sentinel-v1, 3 x u16 IDs | Implemented in Python |
| RP-13 atom-bundle-64x-v1, 6-bit variant + 3 x u14 IDs | Implemented candidate in Python; tests present |
| RP-13 local all-or-nothing expansion, max 16 writes | Implemented in Python candidate |
| RP-13 “2x” useful-state gain | Unmeasured claim |
| RP-13 x64 cross-runtime conformance | Not established by this note |
| RP-13E 19-byte authenticated envelope | Not fully specified in current RP-13E repository |
| RP-13E x256 authenticated bundle | Proposal only; not implemented |
| Table-bound MAC / byte reclamation | Design dependency; cryptographic transcript missing |
| 32 authenticated contexts, dispatch table, Latin interleave | Research items; not verified |

This document records the research split. It does not alter either protocol's normative wire contract.
