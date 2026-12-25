> Historical snapshot: this document records the Python reference freeze at commit
> `3bab853743484fb7c095e351cce660ff510cc1e5`. It is preserved for provenance
> and is not a claim that the current `main` branch or downstream firmware has
> been revalidated against that baseline. Current normative rules remain in
> `RFC0001-DRAFT.md`; current CI evidence must be read from the relevant commit's
> workflow runs.

# Python Reference Implementation (Frozen Conformance Baseline)

**Status:** Frozen executable reference implementation for checking conformance to the RFC. It is not the normative authority.
**Reference branch:** `lweb13-v1-open-join`
**Freeze baseline:** `3bab853743484fb7c095e351cce660ff510cc1e5`

## Authority flow

The written specification is the sole normative authority for protocol and design rules. Authority flows in this order:

1. `RFC0001-DRAFT.md` — **Normative authority (the law).** If code contradicts the RFC, the code is wrong. Change the RFC first when a design rule intentionally changes.
2. `vectors.json` — **Language-agnostic conformance contract.** Exact frame bytes, injected monotonic timestamps, peer context, and expected outcomes/state snapshots are derived from the RFC. Vectors operationalize the RFC; they do not override it.
3. `rp13_codec.py` and `rp13_state_engine.py` — **Python reference implementation.** Readable, fast-to-test executable models used to expose ambiguities and verify that the RFC can be implemented consistently. They are not protocol authorities.
4. JavaScript/browser and ESP32/firmware — **Runtime implementations.** They MUST conform to the RFC and pass the shared vectors. They MUST NOT invent admission, lease, or state rules independently.
5. Tests — **Verification tools.** Tests check implementations against the RFC-derived vectors; a passing test suite does not legitimize behavior that conflicts with the RFC.

If an ambiguity is discovered, resolve it in `RFC0001-DRAFT.md` first, then update vectors, Python, and downstream ports in that order. If Python disagrees with the RFC, fix Python and its tests—not the RFC by default.

## Freeze rules

- Do not change Python behavior merely to make a downstream port easier.
- Any intentional protocol or state-behavior change must first update the RFC and add or revise a machine-readable golden vector that demonstrates the new rule.
- The Python implementation and tests must pass before a change is considered accepted.
- Keep time injectable: receiver behavior uses caller-supplied monotonic milliseconds. Do not introduce wall-clock reads, sleeps, network access, or hardware dependencies into the reference engine.
- Keep state snapshots deterministic through `state_digest()`; use them to compare independent implementations.
- Preserve the exact 13-byte v1 frame contract. Do not silently expand frames or repurpose registered fields.
- A downstream implementation must demonstrate parity against the shared vectors and relevant state transitions before it is treated as conformant.

## Canonical receiver interface

- `StateEngine(anchors_bin, peer_lease_ms=45000, page_lease_ms=60000)`
- `register_template(template_id, slots, actions)`
- `install_fax_baseline(peer_id, baseline)`
- `apply_frame(frame, now_ms, peer_ctx=None)` — preferred adapter entry point
- `apply(frame, now_ms, peer_id=None)` — compatibility entry point
- `expire(now_ms)`
- `state_digest()`

The seven canonical admission outcomes are:

- `APPLIED`
- `DROP_MALFORMED`
- `DROP_BAD_ID`
- `DROP_AMBIGUOUS_HOST`
- `DROP_PREREQ_MISMATCH`
- `DROP_OUT_OF_BOUNDS`
- `DROP_EXPIRED_LEASE`

The engine performs frame validation, expiry, identity/attribution, prerequisite/bounds, and lease/mutation handling in a deterministic order. Do not infer behavior from a port's implementation when the RFC and its derived golden vectors specify it.

## Verification gate

Run from the repository root:

```sh
python3 -m unittest tests.test_state_engine
python3 test_conformance.py
```

The GitHub Actions run for freeze baseline `3bab853743484fb7c095e351cce660ff510cc1e5` reports the RP13/LWeb13 protocol job successful, including Python compilation, golden vectors/fuzzing, unit tests, and anchor/CRC generation.

The separate firmware workflow's Python conformance job also passed at this baseline. Both PlatformIO firmware build jobs failed; therefore this freeze certifies the Python reference test gate only, not ESP32 firmware builds or hardware operation.

## Downstream port sequence

1. Implement and clarify the normative rules in RFC0001-DRAFT.md first.
2. Derive or revise vectors.json from those RFC rules.
3. Validate the rules in the Python reference implementation.
4. Port the RFC-defined behavior to browser JavaScript and verify against the shared vectors/state digests.
5. Only after browser parity, port the same behavior to ESP32 / bridge firmware.
6. Keep transport, relay policy, gateway fetching, and UI rendering outside the receiver state contract unless the RFC explicitly assigns them there.
