# LWeb Resource Engine v1 — candidate two

**Status:** experimental software candidate; local-only reference implementation.
**Repository:** abbotkinney/RP13
**Branch:** `integration/lweb-resource-engine-v1`
**Base:** `integration/unified-rp13-engine-v1`
**Wire authority:** Generation-2 `RFC0001-DRAFT.md`; unchanged.

## Purpose

This is the second independently testable component in the RP13/LWeb Edison experiment. It implements the local-first part of LWeb Resource Resolution v0.1 and the identity/table separation from Resource Tables proposal v0.2.

It is a service above RP13. It does not change RP13 bytes, opcode meanings, anchor pointers, or admission behavior.

## Implemented

- NFC-normalized `lweb://authority/path` canonical names.
- Full SHA-256 RID derived from canonical UTF-8 name.
- Full SHA-256 CID over immutable resource bytes.
- Namespace registry with explicit unsigned test namespace or caller-supplied manifest signature verifier.
- Typed manifest metadata, monotonic revisions, size and expiry checks.
- Local immutable object store keyed by CID.
- Local-first resolution with current, stale, expired, unauthorized, untrusted, unsupported-schema, oversized, missing and offline outcomes.
- Stale data requires explicit caller permission and is marked stale.
- Explicit caller authority allow-list.
- Schema registry and version check.
- Dependency count/depth/cycle bounds and derived reverse dependency lookup.
- Explicit page/slot-to-resource binding.
- RP13 semantic adapter that accepts only an applied `WEB_PATCH` or `WEB_PATCH_EX` outcome from the RP13 Engine. It does not parse frames or accept rejected events.
- Peer/gateway requests are not implemented. If caller enables those paths but no adapter exists, the resolver returns OFFLINE rather than pretending to fetch.

## Security and trust limits

- An unsigned manifest is accepted only in a namespace explicitly configured with `allow_unsigned=True`, and only when the caller also sets `allow_unverified=True`. The result labels it `UNSIGNED_TEST_NAMESPACE`.
- Production namespace signatures require a caller-supplied verifier. This candidate does not define a canonical signed manifest serialization or key-management system.
- SHA-256 verifies content equality with the manifest CID; it does not authenticate the publisher.
- This candidate has no filesystem persistence, peer discovery, gateway client, eviction policy, or network protocol.
- No fetched content is executed.
- The engine's APIs and dataclasses are local Python interfaces, not a wire format.

## Shared semantic contract with RP13 Engine

1. RP13 decodes and admits the fixed 13-byte frame.
2. The RP13 Engine returns an `EngineResult` with `accepted=True` and an applied `ApplyOutcome`.
3. The Resource Engine uses the already provisioned local mapping `(node_id, page_id, slot_id) -> canonical resource name`.
4. Only the accepted semantic outcome is eligible to trigger resource resolution.
5. The Resource Engine resolves the local manifest and CID, returning a typed result and verified bytes.

The resource mapping is local configuration. No new resource name, RID, CID, manifest, locator or handle is smuggled into RP13 v1 frames. `TABLE_PTR` remains a geographic anchor pointer.

## Tests

The test suite includes:
- canonical name and deterministic RID;
- path traversal, percent ambiguity and backslash rejection;
- local current cache hit and CID validation;
- unsigned test namespace policy;
- stale-cache opt-in;
- schema and size rejection;
- namespace authorization;
- absent peer/gateway adapter behavior;
- monotonic manifest revisions and reverse dependencies;
- actual RP13 HELLO -> WEB_OPEN -> WEB_PATCH_EX admission followed by Resource Engine resolution;
- rejected RP13 event cannot trigger lookup;
- missing slot mapping is not guessed.

Run:

```sh
python -m compileall -q .
python -m unittest discover -s tests -v
python test_conformance.py
```

CI success validates software only. It does not validate physical radios, Chirp Bridge, Android, or GPU.

## Deliberately deferred

- Final canonical manifest serialization and signed manifest format.
- Persistent objects/manifests and atomic table-bundle installation.
- Peer and gateway adapters.
- Full reverse dependency invalidation and cache eviction.
- Browser integration with Canoe.
- Any radio or Chirp Bridge path.

These are separate additions after the shared semantic contract is proven.

## Current validation status (2026-12-17)

Fourteen focused Resource Engine tests are committed, including the real RP13 Engine semantic handoff. GitHub Actions run #489 completed successfully on this candidate: Python compile, atom source check, golden vectors/fuzzer, 100 discovered unit tests (including all 14 Resource Engine tests), Game Mode demo, C dispatch and vectors, C atom decoder, anchor generation, JavaScript parity, and browser syntax checks all passed. The log confirms `Ran 100 tests ... OK`. The inherited RP13 Engine tests are included in that total.

A separate legacy firmware workflow was also triggered by the PR; its Python conformance job passed, while its two PlatformIO builds were still running at last inspection. Those are compile checks only, not radio tests.

Latest candidate head before this documentation-only update: `ed3e58e9e1909fef9c4f49aae531c5e8a09cfadc`. Workflow run: https://github.com/abbotkinney/RP13/actions/runs/50097406693.
