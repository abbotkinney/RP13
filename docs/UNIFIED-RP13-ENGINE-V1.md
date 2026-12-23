# Unified RP13 Engine v1 — integration snapshot

**Status:** experimental integration branch; not a ratified release.
**Base:** `lweb13-v1-open-join`.
**Branch:** `integration/unified-rp13-engine-v1`.

## Decision

This branch adds one runtime facade around the Generation-2 RP13 v1 codec and
state engine. It does not replace the wire specification, modify opcode
assignments, or merge divergent histories.

The implemented v1 path uses the existing canonical 13-byte codec and the
existing deterministic StateEngine. It keeps the 13-byte big-endian contract,
local anchors/dictionaries/templates, receiver admission, and state digest.

## What the facade does

- Accepts one explicitly selected wire profile per call.
- Routes RP13 v1 frames through the existing codec and StateEngine.
- Exposes template, dictionary, and FAX-baseline provisioning.
- Exposes deterministic semantic snapshots for cross-component tests.
- Supports a registered protected-profile adapter boundary within the same engine.
- Allows a local per-peer minimum-profile rule to reject downgrade to v1.
- Fails closed on unknown profiles, malformed frames, missing protected
  adapters, and protected-profile exceptions.

## RP13E status — intentionally not fabricated

The facade does **not** claim that RP13E is production-ready or that one of the
experimental 19-byte proposals is canonical. The RFC0001 Generation-2 draft
reserves version bits for a protected profile within this same engine, but does
not specify its envelope, key establishment, nonce, tag, replay window,
rotation, revocation, or downgrade behavior.

A deployment may register an implementation of `ProtectedProfileAdapter`
only after those requirements and cross-language vectors are specified and
reviewed. The adapter must authenticate and enforce replay/epoch/revocation
policy before applying semantics. Authentication failure must not fall back
to RP13 v1.

This is one engine with two profile slots, not two independent runtimes. The
v1 slot is implemented. The RP13E slot is a fail-closed extension point pending
a defensible, ratified protected profile.

## Component boundaries

- **Wire:** `rp13_codec.py` owns the 13-byte RP-13 base frame and its 14-byte RP-13+MNP wrapper. The MNP byte is appended at offset 13; bytes 0–12 are unchanged.
- **State/admission:** `rp13_state_engine.py` owns leases, prerequisites,
  bounds, templates, dictionaries, pointer resolution, and deterministic state.
- **Facade:** `rp13_engine.py` owns profile dispatch and shared runtime entry.
- **Resource Engine (next independent build):** consumes semantic events and
  resolved resource references; owns resource graph, forward/reverse lookup,
  cache and fetch/defer/refuse behavior. It must not redefine RP13 bytes.
- **R-LINK:** separate route/link intelligence; supplies a transport adapter.
- **Chirp Bridge:** gateway/daemon adapter; its own 13-byte header is not RP13.
- **Canoe:** browser/client; consumes Resource Engine results.
- **GPU:** optional presentation/compute backend after CPU validation; never
  performs identity, authorization, integrity or admission decisions.
- **RTT-Ping / SDR / Ghost-SDR:** measurement and signal laboratory services,
  not RP13 wire implementations.

## Test gates

Run:

```sh
python test_conformance.py
python -m unittest discover -s tests -v
python -m compileall -q .
```

The new tests exercise:
- HELLO → WEB_OPEN → WEB_PATCH_EX through one shared state instance;
- TABLE_PTR resolution against the advertised canonical anchor-table hash;
- rejection of mismatched anchor tables;
- strict 13-byte length and version handling;
- protected-profile absence/failure with no v1 fallback;
- peer minimum-profile anti-downgrade behavior.

Existing Generation-2 tests continue to cover golden vectors, fuzzing,
cross-runtime invariants, atom payloads, C dispatch, JavaScript parity, and
firmware compilation.

## Known limitations

- RP13 v1 is plaintext and unauthenticated.
- The RP13E adapter is an interface, not a cryptographic implementation.
- The Python facade does not load or execute WebGPU. GPU remains a separate
  browser-side backend requiring CPU/GPU equivalence tests on actual browsers.
- No end-to-end Canoe ↔ Resource Engine ↔ RP13 integration is claimed.
- No SDR or over-the-air validation is claimed.
- The RFC is still marked experimental draft; this branch is an engineering
  snapshot for independent review, not a standard release.

## Why this branch exists

This is the first Edison-style candidate. It is deliberately based on the
Generation-2 branch with the most complete conformance evidence, while
preserving main and all historic branch heads. A second implementation should
be built independently from this contract, then compared through shared
vectors and semantic resource tests rather than copied code.

## Second independent component: LWeb Resource Engine

The next independently built component should implement the LWeb Resource Resolution v0.1 and Resource Tables proposal v0.2 contracts. It owns canonical resource names, RID/CID identity, manifests, schemas, table generations, local object storage, cache freshness, locator hints, bounded peer/gateway fallback, and typed OK/DEFER/REFUSE results. It consumes semantic outputs from RP13; it does not add wire opcodes or reinterpret TABLE_PTR (which remains a geographic anchor pointer).

The existing `abbotkinney/oscar-resolve` repository is a useful starting point for the bounded local resolver behavior: verified binary tables, content digests, read capabilities, budgets, and explicit OK/DEFER/REFUSE outcomes. It should be integrated through a narrow adapter, not copied into RP13. Its current OSCTABLE v1 header and row representation are little-endian and are not the RP13 big-endian wire format or a ratified LWeb table bundle. Keep those formats separate until the LWeb table bundle is specified with canonical vectors.

Canoe Browser is the client/presentation layer. It should call the Resource Engine and render its result; it should not become the resolver or absorb Oscar's policy authority.

## Additional experimental evidence not adopted as protocol

The RP13E branch `experiment/two-machine-conformance-v0.1` contains an independent-process receiver and two-machine tests for an experimental 19-byte x256 telemetry envelope (13-byte inner payload plus 6-byte tag). This is useful as a test-method reference for independent implementations, but it is not a ratified RP13E profile and is not merged into this RP13 Engine. The experiment branch is substantially diverged from RP13E main and must remain isolated until its security profile is reviewed.


## Execution gate — 2026-12-23

Section 12 is frozen until Phase 2 passes with two physical devices exchanging frames over one real link. Until that gate passes, no new `[DECISION]` entries or wire/protocol expansions are to be added. Parked Section 12 work: capability borrowing, `lweb://map`, password pages, and scan-first. This is an execution freeze, not a new protocol decision.
