import { asBytes, ComputeError, OP_COPY, OP_XOR, OP_FAX } from "./cgpu-core.js";

// Browser-only backend. GPU allocations are temporary working memory, never an LWeb object store.
const WGSL = `
struct Params { length: u32 };
@group(0) @binding(0) var<storage, read> source: array<u32>;
@group(0) @binding(1) var<storage, read> mask: array<u32>;
@group(0) @binding(2) var<storage, read_write> output: array<u32>;
@group(0) @binding(3) var<uniform> params: Params;
@compute @workgroup_size(64)
fn xor_main(@builtin(global_invocation_id) gid: vec3u) {
  let i = gid.x;
  if (i < params.length) { output[i] = source[i] ^ mask[i]; }
}
`;
function align4(n) { return Math.max(4, (n + 3) & ~3); }
function padded(bytes) { const out = new Uint8Array(align4(bytes.length)); out.set(bytes); return out; }

export class LWebCGPUWebGPUBackend {
  constructor({ powerPreference = "high-performance", maxTaskBytes = 16 * 1024 * 1024 } = {}) {
    this.kind = "webgpu"; this.powerPreference = powerPreference; this.maxTaskBytes = maxTaskBytes;
    this.adapter = null; this.device = null; this.pipeline = null; this.status = "uninitialized"; this.lost = null;
  }
  async init() {
    if (!globalThis.navigator?.gpu) { this.status = "unavailable"; return false; }
    try {
      this.adapter = await navigator.gpu.requestAdapter({ powerPreference: this.powerPreference });
      if (!this.adapter) { this.status = "unavailable"; return false; }
      this.device = await this.adapter.requestDevice();
      this.device.lost.then(info => { this.lost = info; this.status = "lost"; });
      const module = this.device.createShaderModule({ code: WGSL });
      this.pipeline = this.device.createComputePipeline({ layout: "auto", compute: { module, entryPoint: "xor_main" } });
      this.status = "ready"; return true;
    } catch (error) { this.status = "failed"; this.error = String(error?.message || error); return false; }
  }
  capabilities() {
    const limits = this.device?.limits;
    return Object.freeze({
      backend: this.kind, status: this.status, operations: [OP_COPY, OP_XOR, OP_FAX],
      features: this.adapter ? [...this.adapter.features].sort() : [],
      limits: limits ? { maxBufferSize: limits.maxBufferSize, maxStorageBufferBindingSize: limits.maxStorageBufferBindingSize, maxComputeWorkgroupsPerDimension: limits.maxComputeWorkgroupsPerDimension } : {},
      powerPreference: this.powerPreference,
    });
  }
  async run(task) {
    if (this.status !== "ready" || !this.device) throw new ComputeError("DEVICE_UNAVAILABLE", "WebGPU device is not ready");
    if (task.operation === OP_COPY) {
      const bytes = asBytes(task.input.bytes, "bytes");
      if (bytes.length > this.maxTaskBytes) throw new ComputeError("TASK_TOO_LARGE", "task exceeds configured byte budget");
      return this._copy(bytes);
    }
    let source, mask;
    if (task.operation === OP_XOR) {
      source = asBytes(task.input.bytes, "bytes"); mask = asBytes(task.input.mask, "mask");
      if (source.length !== mask.length) throw new ComputeError("LENGTH_MISMATCH", "bytes and mask must have equal lengths");
    } else if (task.operation === OP_FAX) {
      source = asBytes(task.input.framebuffer, "framebuffer");
      if (source.length !== 600) throw new ComputeError("INVALID_FRAMEBUFFER", "80x60 framebuffer must be exactly 600 bytes");
      if (!Array.isArray(task.input.rows)) throw new ComputeError("INVALID_ROWS", "rows must be an array");
      mask = new Uint8Array(600); const seen = new Set();
      for (const row of task.input.rows) {
        if (!Number.isInteger(row?.row_y) || row.row_y < 0 || row.row_y >= 60) throw new ComputeError("ROW_OUT_OF_RANGE", "FAX row_y must be in [0, 59]");
        if (seen.has(row.row_y)) throw new ComputeError("DUPLICATE_ROW", "a batch may contain each FAX row only once");
        seen.add(row.row_y); const bytes = asBytes(row.xor_mask, "xor_mask");
        if (bytes.length !== 10) throw new ComputeError("INVALID_ROW_MASK", "FAX row mask must be exactly 10 bytes");
        mask.set(bytes, row.row_y * 10);
      }
    } else throw new ComputeError("UNSUPPORTED_OPERATION", "unsupported WebGPU operation");
    if (source.length > this.maxTaskBytes) throw new ComputeError("TASK_TOO_LARGE", "task exceeds configured byte budget");
    return this._xor(source, mask);
  }
  async _copy(bytes) {
    const device = this.device, data = padded(bytes);
    const src = device.createBuffer({ size: data.length, usage: GPUBufferUsage.COPY_SRC | GPUBufferUsage.COPY_DST });
    const dst = device.createBuffer({ size: data.length, usage: GPUBufferUsage.COPY_DST | GPUBufferUsage.MAP_READ });
    try {
      device.queue.writeBuffer(src, 0, data);
      const encoder = device.createCommandEncoder();
      encoder.copyBufferToBuffer(src, 0, dst, 0, data.length);
      device.queue.submit([encoder.finish()]);
      await dst.mapAsync(GPUMapMode.READ);
      const result = new Uint8Array(dst.getMappedRange().slice(0, bytes.length));
      dst.unmap(); return result;
    } finally { src.destroy(); dst.destroy(); }
  }
  async _xor(sourceBytes, maskBytes) {
    const device = this.device, byteLength = sourceBytes.length;
    const src = padded(sourceBytes), msk = padded(maskBytes), words = src.length / 4;
    if (src.length > device.limits.maxBufferSize || src.length > device.limits.maxStorageBufferBindingSize) throw new ComputeError("BUFFER_LIMIT", "task exceeds WebGPU storage-buffer limits");
    if (Math.ceil(words / 64) > device.limits.maxComputeWorkgroupsPerDimension) throw new ComputeError("DISPATCH_LIMIT", "task exceeds WebGPU dispatch limits");
    const storageUsage = GPUBufferUsage.STORAGE | GPUBufferUsage.COPY_DST;
    const a = device.createBuffer({ size: src.length, usage: storageUsage });
    const b = device.createBuffer({ size: msk.length, usage: storageUsage });
    const out = device.createBuffer({ size: src.length, usage: GPUBufferUsage.STORAGE | GPUBufferUsage.COPY_SRC });
    const params = device.createBuffer({ size: 16, usage: GPUBufferUsage.UNIFORM | GPUBufferUsage.COPY_DST });
    const readback = device.createBuffer({ size: src.length, usage: GPUBufferUsage.MAP_READ | GPUBufferUsage.COPY_DST });
    try {
      device.queue.writeBuffer(a, 0, src); device.queue.writeBuffer(b, 0, msk);
      device.queue.writeBuffer(params, 0, new Uint32Array([words, 0, 0, 0]));
      const bindGroup = device.createBindGroup({ layout: this.pipeline.getBindGroupLayout(0), entries: [
        { binding: 0, resource: { buffer: a } }, { binding: 1, resource: { buffer: b } },
        { binding: 2, resource: { buffer: out } }, { binding: 3, resource: { buffer: params } },
      ]});
      const encoder = device.createCommandEncoder(), pass = encoder.beginComputePass();
      pass.setPipeline(this.pipeline); pass.setBindGroup(0, bindGroup);
      pass.dispatchWorkgroups(Math.ceil(words / 64)); pass.end();
      encoder.copyBufferToBuffer(out, 0, readback, 0, src.length);
      device.queue.submit([encoder.finish()]);
      await readback.mapAsync(GPUMapMode.READ);
      const result = new Uint8Array(readback.getMappedRange().slice(0, byteLength));
      readback.unmap(); return result;
    } finally { for (const buffer of [a, b, out, params, readback]) buffer.destroy(); }
  }
  destroy() { this.status = "destroyed"; this.device?.destroy(); this.device = null; this.adapter = null; this.pipeline = null; }
}
