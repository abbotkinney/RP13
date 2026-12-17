import test from "node:test";
import assert from "node:assert/strict";
import { runCpuOperation, OP_COPY, OP_XOR, OP_FAX, ComputeError } from "../cgpu-core.js";
import { LWebCGPUCPUBackend } from "../cgpu-cpu.js";
import { LWebCompute } from "../cgpu-runtime.js";
import { planReversePointerSchedule } from "../cgpu-schedule.js";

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
    changedRids: ["base"], reverseIndex: { base: ["derived"], derived: ["tile"] },
    tasks: [
      { id: "render-tile", inputRids: ["tile"], dependsOn: ["hydrate-tile"] },
      { id: "hydrate-derived", inputRids: ["derived"] },
      { id: "hydrate-tile", inputRids: ["tile"], dependsOn: ["hydrate-derived"] },
      { id: "unrelated", inputRids: ["other"] },
    ],
  });
  assert.deepEqual(plan.affected_rids, ["base", "derived", "tile"]);
  assert.deepEqual(plan.task_order, ["hydrate-derived", "hydrate-tile", "render-tile"]);
  assert.equal(plan.execution, "PLAN_ONLY");
});
test("reverse schedule includes downstream consumers and prerequisites", () => {
  const plan = planReversePointerSchedule({ changedRids: ["source"], reverseIndex: {}, tasks: [
    { id: "hydrate", inputRids: ["source"] },
    { id: "render", inputRids: ["other"], dependsOn: ["hydrate"] },
    { id: "publish", dependsOn: ["render"] },
  ]});
  assert.deepEqual(plan.task_order, ["hydrate", "render", "publish"]);
});
test("reverse schedule rejects task cycles", () => {
  assert.throws(() => planReversePointerSchedule({ changedRids: ["r"], reverseIndex: {}, tasks: [
    { id: "a", inputRids: ["r"], dependsOn: ["b"] }, { id: "b", inputRids: ["r"], dependsOn: ["a"] },
  ]}), e => e instanceof ComputeError && e.code === "TASK_CYCLE");
});
test("reverse schedule bounds expansion", () => {
  assert.throws(() => planReversePointerSchedule({ changedRids: ["a"], reverseIndex: { a: ["b", "c"] }, maxAffected: 2 }), e => e.code === "SCHEDULE_LIMIT");
});
