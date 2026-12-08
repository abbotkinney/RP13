# Python Reference Authority (Frozen Contract)

**Status:** Frozen reference implementation for RP-13 v1 receiver behavior.
**Reference branch:** `lweb13-v1-open-join`
**Freeze baseline:** `3bab853743484fb7c095e351cce660ff510cc1e5`

## Authority order

For RP-13 v1 behavior, use these artifacts in this order:

1. `RFC0001-DRAFT.md` — normative wire format and receiver-admission requirements.
2. `rp13_codec.py` — canonical Python encoder/decoder and 13-byte frame definitions.
3. `rp13_state_engine.py` — canonical deterministic receiver state and admission behavior.
4. `vectors.json` — shared golden wire, admission, and state-digest vectors.
5. `tests/test_conformance.py` and `tests/test_state_engine.py` — executable conformance requirements.

The Python codec and state engine are the executable reference. JavaScript, browser, gateway, relay, and ESP32 implementations are ports; they must match this reference rather than redefine it.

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

The engine performs frame validation, expiry, identity/attribution, prerequisite/bounds, and lease/mutation handling in a deterministic order. Do not infer behavior from a port's implementation when the Python reference and golden vectors specify it.

## Verification gate

Run from the repository root:

```sh
python3 -m unittest tests.test_state_engine
python3 test_conformance.py
```

The GitHub Actions run for freeze baseline `3bab853743484fb7c095e351cce660ff510cc1e5` reports the RP13/LWeb13 protocol job successful, including Python compilation, golden vectors/fuzzing, unit tests, and anchor/CRC generation.

The separate firmware workflow's Python conformance job also passed at this baseline. Both PlatformIO firmware build jobs failed; therefore this freeze certifies the Python reference test gate only, not ESP32 firmware builds or hardware operation.

## Downstream port sequence

1. Treat Python codec + state engine + vectors as the executable specification.
2. Port the same admission decisions and state transitions to browser JavaScript.
3. Run the shared vectors and compare deterministic state digests.
4. Only after browser parity, port the same behavior to ESP32 / bridge firmware.
5. Keep radio transport, relay policy, and UI rendering outside the Python reference engine unless the RFC explicitly assigns them to the receiver state contract.
