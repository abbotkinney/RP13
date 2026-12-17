import test from "node:test";
import assert from "node:assert/strict";
import { runCpuOperation, OP_COPY, OP_XOR, OP_FAX, ComputeError } from "../cgpu-core.js";
import { LWebCGPUCPUBackend } from "../cgpu-cpu.js";
import { LWebCompute } from "../cgpu-runtime.js";
import { planReversePointerSchedule } from "../cgpu-schedule.js";
const RID = { base:"a".repeat(64), derived:"b".repeat(64), tile:"c".repeat(64), other:"d".repeat(64), source:"e".repeat(64), generated:"f".repeat(64) };

test("CPU copy preserves exact bytes", () => {
  const bytes = Uint8Array.from([0, 1, 127, 255]);
  assert.deepEqual(runCpuOperation(OP_COPY, { bytes }), bytes);
});
test("CPU XOR is bytewise and deterministic", () => {
  assert.deepEqual(runCpuOperation(OP_XOR, { bytes: Uint8Array.of(0xf0, 0x0f), mask: Uint8Array.of(0x0f, 0xf0) }), Uint8Array.of(0xff, 0xff));
});
test("FAX applies a bounded unique 10-byte row mask", () => {
  const framebuffer = new Uint8Array(600), mask = new Uint8Array(10).fill(0xff);
  const output = runCpuOperation(OP_FAX, { framebuffer, rows: [{ row_y: 59, xor_mask: mask }] });
  assert.equal(output.length, 600); assert.equal(output[590], 255); assert.equal(output[599], 255); assert.equal(output[589], 0);
});
test("FAX rejects duplicate rows and invalid masks", () => {
  const row = { row_y: 0, xor_mask: new Uint8Array(10) };
  assert.throws(() => runCpuOperation(OP_FAX, { framebuffer: new Uint8Array(600), rows: [row, row] }), e => e instanceof ComputeError && e.code === "DUPLICATE_ROW");
  assert.throws(() => runCpuOperation(OP_FAX, { framebuffer: new Uint8Array(600), rows: [{ row_y: 0, xor_mask: new Uint8Array(9) }] }), /10 bytes/);
});
test("runtime returns CPU reference output and an honest receipt", async () => {
  const runtime = new LWebCompute({ minGpuBytes: 0 });
  const result = await runtime.run({ id: "copy-1", operation: OP_COPY, input: { bytes: Uint8Array.of(9, 8, 7) } });
  assert.deepEqual(result.output, Uint8Array.of(9, 8, 7));
  assert.equal(result.receipt.backend, "cpu");
  assert.equal(result.receipt.verification, "CPU_REFERENCE");
  assert.equal(result.receipt.timing.type, "end-to-end-host-observed-ms");
});
test("CPU backend advertises supported profiles", async () => {
  const cpu = new LWebCGPUCPUBackend();
  assert.equal((await cpu.run({ operation: OP_COPY, input: { bytes: Uint8Array.of(4, 5) } })).length, 2);
  assert.equal(cpu.capabilities().acceleration, false);
});
test("reverse pointer expansion schedules affected tasks in dependency order", () => {
  const plan = planReversePointerSchedule({
    changedRids: [RID.base], reverseIndex: { [RID.base]: [RID.derived], [RID.derived]: [RID.tile] },
    availableRids: [RID.base, RID.derived, RID.tile],
    tasks: [
      { id: "render-tile", inputRids: [RID.tile], dependsOn: ["hydrate-tile"] },
      { id: "hydrate-derived", inputRids: [RID.derived] },
      { id: "hydrate-tile", inputRids: [RID.tile], dependsOn: ["hydrate-derived"] },
      { id: "unrelated", inputRids: [RID.other] },
    ],
  });
  assert.deepEqual(plan.affected_rids, [RID.base, RID.derived, RID.tile]);
  assert.deepEqual(plan.task_order, ["hydrate-derived", "hydrate-tile", "render-tile"]);
  assert.equal(plan.availability, "INPUTS_AVAILABLE");
  assert.equal(plan.execution, "PLAN_ONLY");
});
test("reverse schedule includes downstream consumers and prerequisites", () => {
  const plan = planReversePointerSchedule({ changedRids: [RID.source], reverseIndex: {}, tasks: [
    { id: "hydrate", inputRids: [RID.source] },
    { id: "render", inputRids: [RID.other], dependsOn: ["hydrate"] },
    { id: "publish", dependsOn: ["render"] },
  ]});
  assert.deepEqual(plan.task_order, ["hydrate", "render", "publish"]);
});
test("reverse schedule blocks tasks with missing resource inputs", () => {
  const plan = planReversePointerSchedule({ changedRids: [RID.source], availableRids: [], tasks: [{ id: "task", inputRids: [RID.source] }] });
  assert.deepEqual(plan.missing_input_rids, [RID.source]);
  assert.equal(plan.execution, "BLOCKED_MISSING_INPUTS");
});
test("reverse schedule rejects malformed resource IDs", () => {
  assert.throws(() => planReversePointerSchedule({ changedRids: ["not-a-rid"] }), e => e instanceof ComputeError && e.code === "INVALID_RID");
});
test("reverse schedule rejects task cycles", () => {
  assert.throws(() => planReversePointerSchedule({ changedRids: [RID.source], reverseIndex: {}, tasks: [
    { id: "a", inputRids: [RID.source], dependsOn: ["b"] }, { id: "b", inputRids: [RID.source], dependsOn: ["a"] },
  ]}), e => e instanceof ComputeError && e.code === "TASK_CYCLE");
});
test("reverse schedule bounds expansion", () => {
  assert.throws(() => planReversePointerSchedule({ changedRids: [RID.base], reverseIndex: { [RID.base]: [RID.derived, RID.tile] }, maxAffected: 2 }), e => e.code === "SCHEDULE_LIMIT");
});
