import test from "node:test";
import assert from "node:assert/strict";
import { RP13AtomRuntime, SlotProfile, ApplyResult } from "../rp13_atoms.js";

const valid = Uint8Array.from(Buffer.from("ff02a80010008000", "hex"));
const invalidPadding = Uint8Array.from(Buffer.from("ff02140010000002", "hex"));
const unknown = Uint8Array.from(Buffer.from("ff0214001018c000", "hex"));
const entries = ["CACHE_NEAR", "NORTH_RIDGE", "ACTIVE"];
const expand = (variant, tokens) => ({
  2: tokens[0], 3: tokens[1], 4: `VARIANT_${variant}`,
});

test("64x exact decode and atomic multi-slot commit", () => {
  const runtime = new RP13AtomRuntime(2, entries);
  const decoded = runtime.decode64x(valid);
  assert.deepEqual(decoded, { variant64: 42, tokens: ["CACHE_NEAR", "NORTH_RIDGE"] });
  const slots = new Map([[2, "old-2"], [3, "old-3"], [4, "old-4"]]);
  const result = runtime.applyPatchExPayload({
    payload: valid, slotId: 2, slotProfile: SlotProfile.ATOM_BUNDLE_64X_V1,
    allowedSlots: new Set([2, 3, 4]), pageSlots: slots, expand64xFn: expand,
  });
  assert.equal(result, ApplyResult.APPLIED);
  assert.deepEqual([...slots], [[2, "CACHE_NEAR"], [3, "NORTH_RIDGE"], [4, "VARIANT_42"]]);
});

test("64x malformed padding and unknown atom leave all slots unchanged", () => {
  const runtime = new RP13AtomRuntime(2, entries);
  for (const payload of [invalidPadding, unknown]) {
    const slots = new Map([[2, "keep-2"], [3, "keep-3"], [4, "keep-4"]]);
    const before = [...slots];
    const result = runtime.applyPatchExPayload({
      payload, slotId: 2, slotProfile: SlotProfile.ATOM_BUNDLE_64X_V1,
      allowedSlots: new Set([2, 3, 4]), pageSlots: slots, expand64xFn: expand,
    });
    assert.equal(result, ApplyResult.DROP_PREREQ_MISMATCH);
    assert.deepEqual([...slots], before);
  }
});

test("0xFF never auto-selects 64x for another provisioned slot profile", () => {
  const runtime = new RP13AtomRuntime(2, entries);
  const slots = new Map([[2, "unchanged"]]);
  const args = {
    payload: valid, slotId: 2, allowedSlots: new Set([2]), pageSlots: slots,
    expand64xFn: expand,
  };
  assert.equal(runtime.applyPatchExPayload({
    ...args, slotProfile: SlotProfile.ATOM_SENTINEL_V1,
  }), ApplyResult.DROP_PREREQ_MISMATCH);
  assert.equal(runtime.applyPatchExPayload({
    ...args, slotProfile: SlotProfile.UTF8_LITERAL,
  }), ApplyResult.DROP_MALFORMED);
  assert.deepEqual([...slots], [[2, "unchanged"]]);
});

test("undeclared expansion target and missing expansion callback are rejected atomically", () => {
  const runtime = new RP13AtomRuntime(2, entries);
  const slots = new Map([[2, "keep"]]);
  const base = {
    payload: valid, slotId: 2, slotProfile: SlotProfile.ATOM_BUNDLE_64X_V1,
    allowedSlots: new Set([2]), pageSlots: slots,
  };
  assert.equal(runtime.applyPatchExPayload({
    ...base, expand64xFn: () => ({ 2: "would-change", 4: "not-allowed" }),
  }), ApplyResult.DROP_PREREQ_MISMATCH);
  assert.equal(runtime.applyPatchExPayload(base), ApplyResult.DROP_PREREQ_MISMATCH);
  assert.deepEqual([...slots], [[2, "keep"]]);
});
