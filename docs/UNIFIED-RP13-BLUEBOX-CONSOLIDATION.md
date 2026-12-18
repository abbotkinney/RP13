# Unified RP13 Authority — BlueBox Consolidation

Status: integration branch; implementation in progress.

## Authority

This branch is based on the current canonical `main`. The existing UnifiedRP13Engine and LWebMapRuntime remain the sole protocol and semantic-state authorities. BlueBox is a capability source, not a second engine.

## Capability integration contract

| BlueBox capability | Unified RP13 destination | Admission rule |
|---|---|---|
| Scout | MNP discovery/crawl service and transport ingress | A received frame is one-way evidence only. |
| Exchange | Shared topology evidence/scoring projection | Never convert expected transmissions into successful deliveries. |
| Routes | RP13 transport routing service | Delivery requires a destination receipt; path claims remain claims until verified. |
| BLE fax carousel | BLE advertisement transport adapter | Decode bounded advertisements, validate CRC and RP13 frame, deduplicate page/sequence, hydrate only complete page snapshots. |
| Switchboard | Fax planner over shared framebuffer state | Sparse XOR is permitted only against a receiver-confirmed baseline; otherwise send a full snapshot. |
| Audio FSK | Audio transport adapter | Preamble/sync/CRC validate transport framing; RP13 admission remains the engine's job. |
| SoCal crawler | External discovery source | Results are inferred/discovered, not proof of radio reachability or identity. |
| Bell/Crunch | Optional event/audio signaling adapters | Detection is not authentication or authorization. |

## Non-negotiable invariants

1. The canonical RP13 v1 frame remains 13 bytes. Transport envelopes do not mutate it.
2. One shared runtime owns protocol admission and topology state. No vendored duplicate RP13 codec, state engine, or engine facade is added as a second authority.
3. MNP identities remain namespaced until explicit, evidence-backed reconciliation with RP13 node IDs.
4. MNP/Scout/crawler declarations do not grant membership, relay permission, device-control permission, or route eligibility.
5. Heard-from-A-to-B is not evidence that B can reach A. Expected frames are not successful delivery receipts.
6. A link becomes routable only after independent bidirectional verification under an authenticated peer/session context.
7. Replay windows and sequence state are scoped to authenticated publisher identity and key epoch. Invalid signatures, stale sequences, and conflicting epochs are rejected without discarding unrelated valid records.
8. Delta synchronization uses stable record IDs, monotonic publisher sequence numbers, explicit tombstones, and deterministic conflict rules. Absence from a delta is not deletion.
9. BLE carousel pages are bounded and isolated by authenticated sender identity plus page generation. A page is committed only after all required rows are present and validated.
10. BLE SIG company identifier 0xFFFF is test-only. Production advertising must use an authorized identifier or a standards-compliant service-data scheme that does not impersonate another company.
11. No physical radio, Bluetooth, acoustic, PSTN, or LoRa interoperability is claimed without hardware testing.

## Integration sequence

- [x] Map BlueBox code to existing RP13/MNP interfaces; retain no duplicate engine.
- [x] Integrate Scout ingress as a transport adapter with bounded transport-endpoint HELLO binding.
- [x] Integrate Exchange evidence into shared topology with directed one-way observations and no inferred loss ratio.
- [x] Integrate Routes as an optional routing service with stable transaction IDs across retries, expiring relay deduplication, idempotent destination delivery, flood/direct retry, and destination reports. RP13 v1 path IDs remain unauthenticated claims.
- [x] Integrate BLE carousel/hydration with bounded page state, sender/page-generation isolation, CRC validation, and rejection of the test company ID 0xFFFF.
- [x] Integrate Switchboard keyframe/TABLE_PTR selection and snapshot/sparse fax planning; sparse updates require exact receiver-reported framebuffer hash.
- [x] Integrate burst-aligned audio FSK, CRC, 2600 Hz attention, and talk-off guard; no continuous clock recovery.
- [ ] Implement the actual MNP wire codec, publisher signatures, replay/sequence state, delta/tombstones, conflict resolution, and identity reconciliation against a reviewed wire specification.
- [ ] Complete new-adapter CI on the final head, cross-runtime vectors/fuzz tests, and hardware acceptance tests.

## Scope honesty

The current `lweb.mnp/1` adapter is a semantic interchange format, not a standardized MNP wire decoder. This branch does not claim wire interoperability until the actual MNP wire specification and key/identity rules are implemented and tested. A different chat thread's attachments are not available in this repository context; only artifacts present in this repository or attached to this conversation can be integrated.

## Implemented adapter code in this branch

- `lweb/bluebox_adapters.py` contains the shared-engine Scout ingress, directed Exchange evidence/scoring, route envelope and RouteNode retry/report state machine, bounded BLE fax carousel/hydrator, anchor-aware Switchboard, audio FSK/talk-off primitives, and full-SHA-256 Bell content store.
- `LWebMapRuntime.process_frame(..., transport=..., endpoint=..., via=...)` now routes transport ingress through ScoutIngress while still calling the existing UnifiedRP13Engine, and projects Exchange evidence into the same topology snapshot. Existing callers that omit transport retain the prior API behavior.
- One-way reception creates a directed discovered edge, not a verified route. Exchange scoring intentionally returns no delivery-reliability estimate unless explicit receipt evidence exists.
- RouteNode keeps one transaction ID across retries. Relay deduplication expires before the retry interval, and destinations cache the delivered frame and resend receipts without redelivering it. No report means unconfirmed, not lost.
- BLE carousel generation uses the HELLO uptime field to scope pages, clears completion on a repeated HELLO, bounds active/completed page caches, and rejects 0xFFFF. The configured company ID in tests is a fixture only, not a claim that it is assigned.
- Bell uses full SHA-256 content digests and integrity-checked reassembly. This is a local content-store primitive, not the original 30-bit BELL wire protocol.
- Audio decode is burst-aligned and has no continuous clock recovery. Audio wake tone is attention only and never grants trust or authorization.

## Still not complete

- The branch does not contain a reviewed MNP wire-format specification, so the existing `lweb.mnp/1` semantic adapter is not represented as an arbitrary MNP packet decoder.
- RP13 v1 has no cryptographic peer identity. Scout's HELLO-to-endpoint association, route relay IDs, and BLE sender hints are not authenticated. Production relay authorization and anti-replay require an authenticated session/profile.
- RouteNode is a reusable transport-layer service; no hardware LoRa/BLE/PSTN adapter is claimed to be physically connected to it in this commit.
- BLE advertising, audio acoustics, LoRa RF, and PSTN modem interoperability remain unverified on physical hardware.

## Moved hark-lweb source consolidated

The moved `abbotkinney/hark-lweb` workspace was inspected and its RP13-relevant work was incorporated here:

- Codex v1 Python/JavaScript codecs, canonical profile table, vectors, documentation, and dispatch integration. The supported items are canonical RP13 v1, the explicitly gated RP13E extension slot, and the bounded JSON MNP semantic bundle.
- The FAX baseline/capability parity patch was applied to the JavaScript StateEngine and the shared Python/JavaScript conformance vectors and tests were added.
- The moved BlueBox Scout/Exchange/Routes/BLE fax/Switchboard/Crunch/Bell capabilities are represented as adapters over the existing RP13 engine and LWebMapRuntime. Bell responses carry a full SHA-256 digest while the legacy six-character sigil remains only a collision-prone lookup hint.

The moved workspace's MCP v2 framing tool is ported under mcp/ with its security tests. It is a separate 25/32-byte outer-envelope codec with a different 12/19-byte payload and an unverified MAC field; it is not the canonical 13-byte RP13 frame codec or the Codex profile table, and remains an isolated inspection/composition tool. Canoe web/android patches target the separate Canoe repository and are not applied to RP13's engine branch.

## Additional integration boundaries

- Codex's MNP item is JSON semantic interchange; it does not turn the absent MNP radio/wire specification into a packet decoder.
- Bell's 30-bit sigil is a lookup hint only. The full digest detects content corruption/collisions, but without publisher signatures it does not authenticate who supplied content.
- The audio 2600 Hz event channel emits only seize/release/busy supervision. It cannot authorize a command.
