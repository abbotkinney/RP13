import { normalizeTask, runCpuOperation, equalBytes, makeReceipt, ComputeError } from "./cgpu-core.js";
import { LWebCGPUCPUBackend } from "./cgpu-cpu.js";
import { LWebCGPUWebGPUBackend } from "./cgpu-webgpu.js";

function inputByteSize(task) {
  if (task.operation === "lweb.fax-xor-rows-80x60.v1") return 600;
  const value = task.input?.bytes ?? task.input?.framebuffer;
  return value?.byteLength || 0;
}
export class LWebCompute {
  constructor({ cpu = new LWebCGPUCPUBackend(), webgpu = null, minGpuBytes = 4096 } = {}) {
    if (!Number.isInteger(minGpuBytes) || minGpuBytes < 0) throw new RangeError("minGpuBytes must be a non-negative integer");
    this.cpu = cpu; this.webgpu = webgpu; this.minGpuBytes = minGpuBytes;
  }
  static async create({ enableWebGPU = true, powerPreference = "high-performance", minGpuBytes = 4096 } = {}) {
    let webgpu = null;
    if (enableWebGPU) {
      const candidate = new LWebCGPUWebGPUBackend({ powerPreference });
      if (await candidate.init()) webgpu = candidate;
      else candidate.destroy();
    }
    return new LWebCompute({ webgpu, minGpuBytes });
  }
  capabilities() {
    return Object.freeze({ standard: "LWeb C-GPU v1", cpu: this.cpu.capabilities(), webgpu: this.webgpu?.capabilities() || { backend: "webgpu", status: "unavailable" }, minGpuBytes: this.minGpuBytes });
  }
  async run(rawTask, { backend = "auto" } = {}) {
    if (!["auto", "cpu", "webgpu"].includes(backend)) throw new ComputeError("INVALID_BACKEND", "backend must be auto, cpu, or webgpu");\n    const task = normalizeTask(rawTask), started = globalThis.performance?.now?.() ?? Date.now();
    const cpuOutput = () => runCpuOperation(task.operation, task.input);
    let output, selected = "cpu", fallback = false, detail = "", verified = false;
    const shouldUseGpu = backend !== "cpu" && this.webgpu?.status === "ready" &&
      inputByteSize(task) >= this.minGpuBytes && task.operation !== "lweb.copy.v1";
    if (backend === "webgpu" && !this.webgpu) throw new ComputeError("BACKEND_UNAVAILABLE", "WebGPU backend is unavailable");
    if (shouldUseGpu) {
      try {
        const gpuOutput = await this.webgpu.run(task);
        if (task.verify) {
          const reference = cpuOutput();
          if (!equalBytes(gpuOutput, reference)) {
            output = reference; selected = "cpu"; fallback = true; detail = "GPU result failed BITWISE comparison; CPU reference returned.";
          } else { output = gpuOutput; selected = "webgpu"; verified = true; }
        } else { output = gpuOutput; selected = "webgpu"; detail = "Verification disabled by caller."; }
      } catch (error) {
        if (backend === "webgpu") throw error;
        output = cpuOutput(); selected = "cpu"; fallback = true; detail = "WebGPU execution failed; CPU reference used: " + String(error?.message || error);
      }
    } else {
      output = cpuOutput();
      if (backend === "webgpu") throw new ComputeError("GPU_NOT_SELECTED", "WebGPU not selected: workload is below the configured threshold or operation is CPU-preferred");
      detail = this.webgpu ? "CPU selected by workload threshold or operation policy." : "CPU selected; WebGPU unavailable.";
    }
    const elapsed = (globalThis.performance?.now?.() ?? Date.now()) - started;
    const receipt = makeReceipt({ task, backend: selected, output, verified, elapsedMs: elapsed, fallback, detail });
    return Object.freeze({ output: new Uint8Array(output), receipt });
  }
  destroy() { this.webgpu?.destroy(); this.cpu?.destroy(); }
}
