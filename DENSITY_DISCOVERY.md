# Density Discovery — Investigation Snapshot

**Status:** hypothesis / investigation record only  
**Scope:** RP-13 v1, LWeb13, Local Expansion Model, Game Profile  
**Normative authority:** `RFC0001-DRAFT.md` remains unchanged and authoritative.

## Executive summary

Two apparent density gains have been reported during experimentation:

1. An apparent **2× useful-state density gain**.
2. An apparent **64× useful-meaning expansion**, first observed as a glitch and now proposed as an intentional Game/Geocache Profile capability.

These are observations reported during development, not yet independently reproduced or measured in this repository. The exact mechanism is **not established**. In particular, no reserved-bit interpretation, alternate atom encoding, 64-entry lookup, or new packing rule is approved by this note.

The safe working interpretation is:

> A compact wire value may select a larger, preinstalled local expansion. The network carries the reverse pointer / state change; the receiver performs deterministic local expansion.

This is consistent with the Local Expansion Model, but does not prove that it explains the reported 64× result.

## Existing verified baseline

The current atom-sentinel-v1 slot encoding in `atom_dictionary.py` is:

```text
byte 0       0xFF sentinel
byte 1       dictionary version
bytes 2..3   atom ID 0 (u16 big-endian)
bytes 4..5   atom ID 1 (u16 big-endian)
bytes 6..7   atom ID 2 (u16 big-endian)
```

That is three 16-bit atom references in the existing eight-byte `WEB_PATCH_EX` value field. Atom ID zero is canonical trailing padding. The decoder rejects unknown IDs, a dictionary-version mismatch, and non-canonical padding. The current Game Profile v1 documents atomic state bundles, but explicitly says the existing three-atom capacity and eight-byte limit remain unchanged.

The base RP-13 frame remains exactly 13 bytes. This investigation does not change any opcode, header, field, padding rule, dictionary encoding, or RFC text.

## Reported gains — not yet verified

### A. Apparent 2× gain

Candidate explanations to test, not decisions:

- A denser application-level representation that maps one admitted atom to multiple declared logical effects.
- A state-bundle atom that expands into multiple independent local updates.
- A more compact atom/token selection strategy in the local dictionary.

The proposed 12-bit / 14-bit packing and high-bit pair-flag ideas are **not implemented or accepted**. They would need a complete byte-level specification, collision analysis, strict decoder behavior, and compatibility vectors before consideration.

### B. Apparent 64× expansion

A 64-way local expansion is plausible if a compact value selects one of 64 precomputed, profile-local entries. That would be a local table lookup, not 64× additional bytes transmitted.

Possible causes to investigate:

1. **Template-local lookup:** a compact selector chooses one of 64 deterministic preinstalled expansions.
2. **Reserved/padding-bit leakage:** an implementation may have treated bits differently. This is a compatibility hazard, not a feature, until the exact existing contract and observed bytes are inspected.
3. **Dictionary/profile mode selection:** a profile-local mode or dictionary entry may select a larger expansion.

No one of these is established. Do not infer that the current atom decoder permits additional discriminator bits: its current format requires canonical padding and rejects malformed encodings.

## Required evidence before promotion

Capture the exact before/after evidence for the observed case:

- Exact 13-byte frame(s), as transmitted.
- Decoded opcode and payload fields.
- Exact eight-byte `WEB_PATCH_EX` value payload.
- Dictionary binary or source, dictionary version, and CRC.
- Game Profile manifest and version.
- Template ID and slot encoding declaration.
- Receiver implementation/version and admission result.
- Local state immediately before and after expansion.
- A reproducible minimal test showing the reported 2× and 64× outcomes.

Measure density explicitly. Report both:
- **Wire density:** logical state changes represented per transmitted frame/byte.
- **Expansion factor:** local effects produced per admitted selector or atom.

Do not call local expansion a physical bitrate increase. It increases useful local meaning per received frame; it does not increase radio throughput or payload capacity.

## Proposed profile-extension contract (not yet adopted)

If evidence confirms a 64-entry local expansion, define it as a versioned Game or Geocache Profile extension, not a protocol change.

The extension specification must define:

1. Stable extension/profile identifier and version.
2. Required dictionary ID and exact minimum dictionary version.
3. Required template and slot declarations.
4. Exact selector-to-table mapping, including bounds and canonical encoding.
5. Deterministic expansion semantics with no wall-clock, random, packet-arrival, or hidden mutable-state dependence.
6. Whole-expansion validation before any state mutation; all-or-nothing commit.
7. Compatibility behavior:
   - Unknown optional event/extension: ignore without mutation.
   - Unknown required selector or required profile asset: reject the update.
   - Missing or mismatched required dictionary/profile version: reject before application.
8. Admission behavior: Identity, Prerequisites/Bounds, and Lease remain mandatory. The frame itself is still plaintext and unauthenticated in RP-13 v1; trusted identity evidence must come from the transport or gateway context.

A minimum dictionary/profile version is necessary but not sufficient: receivers must also identify the extension and understand its exact semantics. Version numbers must never be overloaded as undocumented mode bits.

## Atomicity and safety invariants

- The entire selected expansion is validated before the first write.
- Any invalid target, unknown required atom, out-of-range selector, unsupported extension, or missing required asset rejects the whole update.
- No partial state mutation is observable.
- A 64-entry lookup is permitted only when the complete table and its version are locally installed and deterministic.
- Unknown optional events may be ignored; unknown required state must fail closed.
- No profile extension bypasses any of the three admission gates.
- No secret or sensitive data is placed in plaintext RP-13 v1 frames.

## Next implementation step

Do not change the current wire encoding yet. First add a reproduction fixture from the actual observed frame and local assets. Then compare the baseline decoder and expansion path against the observed result. Only after the root cause is demonstrated should a separate, versioned profile-extension document, vectors, and tests be added.

## Repository state at snapshot

- Working branch: `lweb13-v1-open-join`
- Pull request: [#1](https://github.com/abbotkinney/RP13/pull/1)
- Base RFC: unchanged.
- Current atom-sentinel-v1 encoding: unchanged.
- Game Profile v1: unchanged.
- No 2× or 64× encoding feature has been implemented or declared interoperable by this snapshot.
