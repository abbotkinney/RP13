# RP-13 Backwards Build and State Admission

## Build order

1. **Screen first:** finish the offline phone/browser templates and their dummy-data behavior.
2. **Local memory second:** freeze template IDs, `(node_id, page_id, slot_id)` fields, button IDs, anchor bytes, and FAX baseline requirements.
3. **Pointer feeders third:** source adapters emit only the existing 13-byte opcodes needed by those slots.
4. **Transport last:** LoRa, UDP, WebSocket, and captive portal ferry complete 13-byte frames without interpreting application meaning.

This keeps the wire format subordinate to real screen needs. It does not authorize inventing new opcodes before a screen slot or action requires one.

## Admission pipeline

`RFC0001-DRAFT.md` is the sole normative authority. `rp13_state_engine.py` is the deterministic Python reference implementation used to test the RFC's admission rules. Every call to `apply(frame, now_ms, peer_id=None)` first expires stale state, then applies identity, prerequisite, and lease checks before mutation.

- **Identity:** node IDs 0 and 65535 are reserved. HELLO and KEYFRAME carry explicit IDs. WEB_OPEN and WEB_PATCH_EX carry explicit host/page identity. Legacy WEB_PATCH and WEB_ACTION are accepted only when one live page owner exists. TABLE_PTR and FAX_DELTA require a live transport peer context.
- **Prerequisites:** TABLE_PTR requires a live HELLO table hash equal to CRC-32/ISO-HDLC of local `anchors.bin`, plus an in-range anchor index. KEYFRAME_GPS remains the mismatch fallback. FAX_DELTA requires a live peer and installed 600-byte 80×60 1bpp baseline. Web patches require an open page, nonzero slot, and a slot registered in the locally cached template.
- **Leases:** peers expire after 45 seconds by default; pages expire after 60 seconds. Time is supplied as monotonic milliseconds. Expiry is evaluated before every frame and can also be called explicitly. Expired peers lose their FAX baseline; expired pages release page-ID ownership.

The result is an `ApplyResult` with explicit `ApplyReason` values including `APPLIED`, `DROP_BAD_ID`, `DROP_HASH_MISMATCH`, `DROP_AMBIGUOUS_HOST`, `DROP_EXPIRED_LEASE`, and `DROP_OUT_OF_BOUNDS`.

CRC-32 is a mismatch/corruption check, not authentication. RP-13 v1 remains plaintext and unauthenticated. The engine is a software reference; it does not certify RF operation or imply that ESP32 firmware has been brought to feature parity.

## Normative authority and reference implementation

[`RFC0001-DRAFT.md`](RFC0001-DRAFT.md) is the sole normative authority. [`PYTHON_REFERENCE_AUTHORITY.md`](PYTHON_REFERENCE_AUTHORITY.md) documents the authority flow and the frozen Python reference baseline. `vectors.json` is the language-agnostic conformance contract derived from the RFC; Python validates it, and browser/firmware ports must match it. Resolve design changes in the RFC first, then update vectors, Python, and downstream ports.

## Verification

Run:

```sh
python3 -m unittest tests.test_state_engine
python3 test_conformance.py
```

The tests cover mismatched anchor hashes with KEYFRAME fallback, two hosts sharing page 1, exact 0x23 targeting, ambiguous 0x21 rejection, lease cleanup and ownership reuse, reserved IDs, missing peer context, and FAX baseline/bounds.
