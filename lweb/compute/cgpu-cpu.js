import { runCpuOperation } from "./cgpu-core.js";
export class LWebCGPUCPUBackend {
  constructor() { this.kind = "cpu"; this.status = "ready"; }
  capabilities() {
    return Object.freeze({ backend: this.kind, operations: ["lweb.copy.v1", "lweb.xor-bytes.v1", "lweb.fax-xor-rows-80x60.v1"], maxInputBytes: 16 * 1024 * 1024, acceleration: false });
  }
  async run(task) { return runCpuOperation(task.operation, task.input); }
  destroy() { this.status = "destroyed"; }
}
