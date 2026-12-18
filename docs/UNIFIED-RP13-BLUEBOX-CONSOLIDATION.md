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

- [ ] Map BlueBox code to existing RP13/MNP interfaces; retain no duplicate engine.
- [ ] Integrate Scout ingress as a transport adapter with strict source/peer binding.
- [ ] Integrate Exchange evidence into shared topology without false delivery accounting.
- [ ] Integrate Routes as an optional routing service with directed path evidence and authenticated receipts.
- [ ] Integrate BLE carousel and hydration with bounded state, sender isolation, and production-safe advertising format.
- [ ] Integrate Switchboard planning against confirmed framebuffer baselines.
- [ ] Integrate audio FSK as a transport codec; retain explicit limitations around clock recovery.
- [ ] Implement MNP packet codec, publisher signatures, replay/sequence state, delta/tombstones, conflict resolution, and identity reconciliation against a reviewed wire specification.
- [ ] Add cross-runtime vectors, fuzz tests, full CI, and hardware acceptance tests.

## Scope honesty

The current `lweb.mnp/1` adapter is a semantic interchange format, not a standardized MNP wire decoder. This branch does not claim wire interoperability until the actual MNP wire specification and key/identity rules are implemented and tested. A different chat thread's attachments are not available in this repository context; only artifacts present in this repository or attached to this conversation can be integrated.
