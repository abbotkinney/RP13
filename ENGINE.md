# RP13 / LWeb Unified Engine

**Canonical development branch:** `main`  
**Independent competitor:** `race/bluebox` (preserve exactly; do not merge, squash, rebase, rename, force-push, or delete it).

This repository's `main` branch is the single integrated RP13/LWeb engine. The former `integration/unified-rp13-engine-v1` branch is behind `main`; it is not a second development target.

## One engine, clear component boundaries

| Component | Canonical implementation | Responsibility |
|---|---|---|
| RP13 core | `rp13_engine.py`, `rp13_codec.py` | Canonical frame codec, admission, peer state, capabilities and deterministic state transitions. |
| LWeb resources | `lweb_resource_engine.py` | Local-first `lweb://` resource identity, manifests, content resolution and reverse references. |
| Map / topology | `lweb_map_runtime.py`, `lweb/map/` | Projects admitted RP13 state and external observations into one graph used for both display and route selection. |
| Compute | `lweb/compute/` | CPU reference implementation and optional WebGPU acceleration. Verification compares accelerated output with the CPU reference when requested. |
| Fax / image transfer | `stateless_fax_bridge.py`, `audio_fsk_transport.py`, `audio_fsk_bridge.py` | Uses existing RP13 HELLO and FAX_DELTA frames to reconstruct 80x60, 600-byte images and publish complete resources. No new wire opcode. |

These are modules of one engine, not competing engines or independent protocols.

## Product boundaries

- **Canoe** is a user-facing browser / local-network portal that consumes LWeb. It does not own a second RP13 engine.
- **Oscar** is a resource supervisor and decision layer. It observes and evaluates requests; it does not replace RP13 state/admission or invent a wire protocol.
- **Venice Oracle** owns federation and governance records/contracts. It is not a duplicate runtime engine.
- **BlueBox** remains an independent implementation and competitor on `race/bluebox`. Its branch and history are not to be imported wholesale or rewritten.

## Branch operating rule

Only two branches are maintained as active development lines in this repository:

1. `main` — canonical RP13/LWeb engine.
2. `race/bluebox` — independent BlueBox competitor, preserved unchanged.

Do not create additional feature, integration, experiment, or release branches. Existing non-canonical refs are historical material until their unique changes have been audited and reconciled. Do not delete or rewrite them merely to make the branch list look clean; preserve any unique work before cleanup. New accepted implementation work goes directly into `main` through a reviewed, tested change.

## Verification boundary

The topology integration at commit `446bbb9354d853be9a1df301884437c11610ab1c` passed both RP-13 Conformance & Firmware CI and RP13/LWeb13 conformance CI. Earlier unified-engine integration records report Python, JavaScript, map, C-GPU reference, audio fixture, and fax self-hydration checks passing.

These are software checks. They do **not** establish live RF, acoustic, PSTN, satellite, WebGPU-on-device, or physical-hardware operation. Public topology observations remain receive-only and do not confer identity, membership, or authorization.

A proposed PSTN/T.30 ingress candidate is not part of the canonical engine until its missing hardware/control-plane adapters and full validation are complete.
