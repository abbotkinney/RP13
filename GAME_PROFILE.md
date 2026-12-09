# RP-13 Game Profile v1

**Status:** application-profile contract; non-normative to `RFC0001-DRAFT.md`.
**Wire compatibility:** unchanged 13-byte RP-13 v1 frames; no new opcodes.

## 1. Purpose

A Game Profile binds locally installed templates, entities, slots, atom dictionaries, state bundles, and deterministic simulation rules. The network carries explicit player actions and authoritative state changes. It does not carry animation frames, map tiles, markup, scripts, or raw map geometry.

The profile is loaded before a session. Nodes with different or missing required profile assets MUST NOT apply profile-dependent updates.

## 2. Manifest format

A v1 manifest is UTF-8 JSON with these required top-level fields:

| Field | Meaning |
|---|---|
| `schema_version` | Integer, exactly 1 for this format |
| `profile_id` | Stable deployment-local identifier |
| `frame_size` | Must equal 13 |
| `required_opcodes` | Existing opcode names required by the profile |
| `dictionaries` | Required local dictionary IDs and versions |
| `templates` | Template IDs and declared slot/action IDs |
| `entities` | Stable local entity IDs, kind, template, page, and initial state |
| `state_bundles` | Named atomic application events and their bounded effects |
| `simulation` | Deterministic fixed-step simulation parameters |

Unknown top-level fields are ignored by this reference loader for forward-compatible metadata. Unknown required fields within a known construct are not silently inferred.

## 3. IDs and local assets

Entity IDs are profile-local identifiers, not node IDs and not fields added to the RP-13 frame. A manifest binds each entity to an installed template and page. Template slot/action declarations must agree with the installed template registry at runtime.

Dictionary files remain independent, versioned local assets. The profile lists the required dictionary IDs and versions; it does not embed or transmit their contents.

## 4. State bundles

A state bundle is an application-defined atom name whose manifest entry expands to a bounded list of local effects. Supported v1 effects in this reference implementation are:

- `set_slot`: set one declared slot to a bounded scalar value.
- `increment_score`: add a bounded integer to a declared score field.

The complete bundle is validated before any effect is committed. If any target entity, slot, effect type, or value is invalid, the entire bundle is rejected and state remains unchanged.

Unknown optional event atoms are ignored. Unknown atoms used as required slot values are rejected by the underlying RP-13 atom decoder. Unknown dictionary versions and invalid padding are rejected by that decoder before application dispatch.

A bundle is carried as an ordinary atom in the existing atom-sentinel payload. It is not a new opcode or a new binary encoding. The existing three-atom payload capacity and eight-byte value limit remain unchanged.

## 5. Simulation

Simulation uses integer fixed-point state and a fixed tick duration. The engine advances only when the host calls `step()`; it does not depend on wall-clock time, floating-point integration, packet arrival cadence, or hidden background timers. Rendering may interpolate locally at 30–60 FPS, but rendering cadence is not a wire requirement.

Authoritative corrections replace declared state values. Implementations should bound prediction duration and resynchronize from later authoritative updates. This reference engine provides a deterministic fixed-step movement primitive and explicit correction API; it is not a production lockstep multiplayer engine.

## 6. Relationship to the three gates

The Game Profile does not bypass admission. The receiver must first accept the RP-13 frame through Identity, Prerequisites/Bounds, and Lease. Only an admitted `APPLIED` result may be passed to the local game layer.

Gate 1 identity evidence is external to the v1 frame. A profile cannot authenticate a sender by reading an entity ID, page ID, or atom.

## 7. Geocache overlay

Geocache records are local entities with cache identifiers, metadata, map-tile references, and proximity state. GPS acquisition, coordinate math, map rendering, and tile lookup remain local. The network communicates derived events such as `CACHE_APPROACHING`, `CACHE_DISCOVERED`, or `CACHE_CLAIMED` using preinstalled atom names and local bundle definitions.

Never transmit private or precise coordinates merely because the local application has them. RP-13 v1 is plaintext and unauthenticated.

## 8. Non-goals

This profile does not define new opcodes, variable-length frames, fragmentation, sequence numbers, reassembly, transport reliability, cryptographic authentication, map distribution, or a universal game engine.
