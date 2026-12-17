// LWeb C-GPU v1: small LWeb-owned compute contract; backend details stay private.
export const CGPU_VERSION = 1;
export const RESULT_PROFILES = Object.freeze({
  BITWISE: "BITWISE",
  NUMERIC_BOUNDED: "NUMERIC-BOUNDED",
  VISUAL: "VISUAL",
});
export const OP_COPY = "lweb.copy.v1";
export const OP_XOR = "lweb.xor-bytes.v1";
export const OP_FAX = "lweb.fax-xor-rows-80x60.v1";

export class ComputeError extends Error {
  constructor(code, message) { super(message); this.name = "ComputeError"; this.code = code; }
}
export function asBytes(value, name = "input") {
  if (value instanceof Uint8Array) return new Uint8Array(value);
  if (value instanceof ArrayBuffer) return new Uint8Array(value.slice(0));
  if (ArrayBuffer.isView(value)) return new Uint8Array(value.buffer.slice(value.byteOffset, value.byteOffset + value.byteLength));
  throw new ComputeError("INVALID_INPUT", name + " must be bytes");
}
export function normalizeTask(task) {
  if (!task || typeof task !== "object" || typeof task.id !== "string" || !task.id) {
    throw new ComputeError("INVALID_TASK", "task.id is required");
  }
  if (![OP_COPY, OP_XOR, OP_FAX].includes(task.operation)) {
    throw new ComputeError("UNSUPPORTED_OPERATION", "unsupported C-GPU operation: " + task.operation);
  }
  return Object.freeze({ id: task.id, operation: task.operation, input: task.input || {}, verify: task.verify !== false });
}
export function digestBytes(bytes) {
  // Synchronous, deterministic non-cryptographic receipt checksum for diagnostics only.
  // Content-addressed LWeb publication MUST use the Resource Engine's SHA-256 CID.
  let h1 = 0x811c9dc5;
  for (const b of bytes) { h1 ^= b; h1 = Math.imul(h1, 0x01000193) >>> 0; }
  return h1.toString(16).padStart(8, "0");
}
export function runCpuOperation(operation, input) {
  if (operation === OP_COPY) return asBytes(input.bytes, "bytes");
  if (operation === OP_XOR) {
    const a = asBytes(input.bytes, "bytes"), b = asBytes(input.mask, "mask");
    if (a.length !== b.length) throw new ComputeError("LENGTH_MISMATCH", "bytes and mask must have equal lengths");
    const out = new Uint8Array(a.length);
    for (let i = 0; i < a.length; i++) out[i] = a[i] ^ b[i];
    return out;
  }
  if (operation === OP_FAX) {
    const out = asBytes(input.framebuffer, "framebuffer");
    if (out.length !== 600) throw new ComputeError("INVALID_FRAMEBUFFER", "80x60 1bpp framebuffer must be exactly 600 bytes");
    if (!Array.isArray(input.rows)) throw new ComputeError("INVALID_ROWS", "rows must be an array");
    const seen = new Set();
    for (const row of input.rows) {
      if (!row || !Number.isInteger(row.row_y) || row.row_y < 0 || row.row_y >= 60) {
        throw new ComputeError("ROW_OUT_OF_RANGE", "FAX row_y must be in [0, 59]");
      }
      if (seen.has(row.row_y)) throw new ComputeError("DUPLICATE_ROW", "a batch may contain each FAX row only once");
      seen.add(row.row_y);
      const mask = asBytes(row.xor_mask, "xor_mask");
      if (mask.length !== 10) throw new ComputeError("INVALID_ROW_MASK", "FAX row mask must be exactly 10 bytes");
      const offset = row.row_y * 10;
      for (let x = 0; x < 10; x++) out[offset + x] ^= mask[x];
    }
    return out;
  }
  throw new ComputeError("UNSUPPORTED_OPERATION", "unsupported C-GPU operation");
}
export function equalBytes(a, b) {
  if (!(a instanceof Uint8Array) || !(b instanceof Uint8Array) || a.length !== b.length) return false;
  let diff = 0; for (let i = 0; i < a.length; i++) diff |= a[i] ^ b[i];
  return diff === 0;
}
export function makeReceipt({ task, backend, output, verified, elapsedMs, fallback = false, detail = "" }) {
  return Object.freeze({
    schema: "lweb.cgpu.receipt.v1", task_id: task.id, operation: task.operation,
    backend, result_profile: RESULT_PROFILES.BITWISE,
    output_bytes: output.length, diagnostic_checksum32: digestBytes(output),
    verification: verified ? "BITWISE_MATCH" : backend === "cpu" ? "CPU_REFERENCE" : "NOT_VERIFIED",
    timing: { type: "end-to-end-host-observed-ms", value: Number.isFinite(elapsedMs) ? elapsedMs : null },
    fallback, detail,
  });
}
