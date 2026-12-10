/* RP13 WebGPU batch resolver. CPU validation remains the reference/fallback. */
const WGSL = `
struct Params { count: u32, anchor_count: u32, _pad0: u32, _pad1: u32 };
@group(0) @binding(0) var<storage, read> frames: array<vec4<u32>>;
@group(0) @binding(1) var<storage, read> anchors: array<vec2<i32>>;
@group(0) @binding(2) var<storage, read_write> output: array<vec4<i32>>;
@group(0) @binding(3) var<uniform> params: Params;
fn signed16(v: u32) -> i32 {
  let n = i32(v & 0xffffu);
  return select(n, n - 65536, (n & 32768) != 0);
}
@compute @workgroup_size(64)
fn resolve(@builtin(global_invocation_id) gid: vec3<u32>) {
  let i = gid.x;
  if (i >= params.count) { return; }
  let a = frames[i].x; let b = frames[i].y; let c = frames[i].z;
  let mode = (a >> 28u) & 15u;
  let node = (a >> 24u) & 15u;
  var status = 0;
  var lat = 0;
  var lon = 0;
  if (mode == 1u) {
    lat = bitcast<i32>(((a & 255u) << 24u) | (b >> 8u));
    lon = bitcast<i32>(((b & 255u) << 24u) | (c >> 8u));
    if (lat < -900000000 || lat > 900000000 || lon < -1800000000 || lon > 1800000000) {
      status = -1;
    } else { status = 1; }
  } else if (mode == 2u) {
    let idx = (a >> 8u) & 65535u;
    let dx = signed16(((a & 255u) << 8u) | (b >> 24u));
    let dy = signed16((b >> 8u) & 65535u);
    if (idx >= params.anchor_count) {
      status = -2;
    } else {
      let anchor = anchors[idx];
      lon = anchor.y + dx;
      lat = anchor.x + dy;
      if (lat < -900000000 || lat > 900000000 || lon < -1800000000 || lon > 1800000000) {
        status = -3;
      } else { status = 2; }
    }
  } else {
    status = -4;
  }
  output[i] = vec4<i32>(status, i32(node), lat, lon);
}`;
const FRAME_BYTES = 13;
export class RP13WebGPU {
  constructor({ anchors, onResults = () => {}, onStatus = () => {} }) {
    this.anchors = anchors; this.onResults = onResults; this.onStatus = onStatus;
    this.device = null; this.pipeline = null; this.anchorBuffer = null;
  }
  async init() {
    if (!navigator.gpu) throw new Error("WebGPU is unavailable in this browser/context.");
    const adapter = await navigator.gpu.requestAdapter();
    if (!adapter) throw new Error("No WebGPU adapter is available.");
    this.device = await adapter.requestDevice();
    this.device.lost.then(info => this.onStatus("WebGPU device lost: " + info.message));
    const module = this.device.createShaderModule({ code: WGSL });
    this.pipeline = this.device.createComputePipeline({ layout: "auto", compute: { module, entryPoint: "resolve" } });
    const packed = new Int32Array(this.anchors.length * 2);
    this.anchors.forEach((a, i) => { packed[i * 2] = a.lat; packed[i * 2 + 1] = a.lon; });
    this.anchorBuffer = this.device.createBuffer({ size: packed.byteLength, usage: GPUBufferUsage.STORAGE | GPUBufferUsage.COPY_DST });
    this.device.queue.writeBuffer(this.anchorBuffer, 0, packed);
    this.onStatus("WebGPU ready — " + this.anchors.length + " shared anchors uploaded.");
    return this;
  }
  async resolveBatch(inputFrames) {
    if (!this.device) throw new Error("Call init() before resolveBatch().");
    if (!Array.isArray(inputFrames) || inputFrames.length === 0) return [];
    const count = inputFrames.length, packed = new Uint32Array(count * 4);
    for (let i = 0; i < count; i++) {
      const f = inputFrames[i] instanceof Uint8Array ? inputFrames[i] : new Uint8Array(inputFrames[i]);
      if (f.byteLength !== FRAME_BYTES) throw new Error("Every RP13 frame must be exactly 13 bytes.");
      const word = (offset) => (((f[offset] || 0) << 24) | ((f[offset + 1] || 0) << 16) | ((f[offset + 2] || 0) << 8) | (f[offset + 3] || 0)) >>> 0;
      packed[i * 4] = word(0); packed[i * 4 + 1] = word(4); packed[i * 4 + 2] = word(8);
      packed[i * 4 + 3] = ((f[12] || 0) << 24) >>> 0;
    }
    const usage = GPUBufferUsage.STORAGE | GPUBufferUsage.COPY_DST;
    const frames = this.device.createBuffer({ size: packed.byteLength, usage });
    const output = this.device.createBuffer({ size: count * 16, usage: GPUBufferUsage.STORAGE | GPUBufferUsage.COPY_SRC });
    const params = this.device.createBuffer({ size: 16, usage: GPUBufferUsage.UNIFORM | GPUBufferUsage.COPY_DST });
    const readback = this.device.createBuffer({ size: count * 16, usage: GPUBufferUsage.COPY_DST | GPUBufferUsage.MAP_READ });
    this.device.queue.writeBuffer(frames, 0, packed);
    this.device.queue.writeBuffer(params, 0, new Uint32Array([count, this.anchors.length, 0, 0]));
    const bind = this.device.createBindGroup({ layout: this.pipeline.getBindGroupLayout(0), entries: [
      { binding: 0, resource: { buffer: frames } }, { binding: 1, resource: { buffer: this.anchorBuffer } },
      { binding: 2, resource: { buffer: output } }, { binding: 3, resource: { buffer: params } }
    ]});
    const encoder = this.device.createCommandEncoder();
    const pass = encoder.beginComputePass(); pass.setPipeline(this.pipeline); pass.setBindGroup(0, bind);
    pass.dispatchWorkgroups(Math.ceil(count / 64)); pass.end();
    encoder.copyBufferToBuffer(output, 0, readback, 0, count * 16);
    this.device.queue.submit([encoder.finish()]);
    await readback.mapAsync(GPUMapMode.READ);
    const raw = new Int32Array(readback.getMappedRange().slice(0));
    const results = Array.from({ length: count }, (_, i) => ({ status: raw[i*4], node: raw[i*4+1], lat_e7: raw[i*4+2], lon_e7: raw[i*4+3] }));
    readback.unmap();
    for (const b of [frames, output, params, readback]) b.destroy();
    this.onResults(results);
    return results;
  }
  destroy() { this.anchorBuffer?.destroy(); this.device?.destroy(); this.device = null; }
}
export function resolveCPU(frame, anchors) {
  const f = frame instanceof Uint8Array ? frame : new Uint8Array(frame);
  if (f.length !== FRAME_BYTES) throw new Error("RP13 frame must be exactly 13 bytes");
  const v = new DataView(f.buffer, f.byteOffset, f.byteLength), mode = f[0] >>> 4, node = f[0] & 15;
  if (mode === 1) {
    const lat_e7 = v.getInt32(3, false), lon_e7 = v.getInt32(7, false);
    if (lat_e7 < -900000000 || lat_e7 > 900000000 || lon_e7 < -1800000000 || lon_e7 > 1800000000) throw new Error("Absolute coordinate out of range");
    return { status: 1, node, lat_e7, lon_e7 };
  }
  if (mode === 2) {
    const idx = v.getUint16(1, false);
    if (idx >= anchors.length) throw new Error("Unknown anchor index");
    const lat_e7 = anchors[idx].lat + v.getInt16(5, false), lon_e7 = anchors[idx].lon + v.getInt16(3, false);
    if (lat_e7 < -900000000 || lat_e7 > 900000000 || lon_e7 < -1800000000 || lon_e7 > 1800000000) throw new Error("Resolved coordinate out of range");
    return { status: 2, node, lat_e7, lon_e7 };
  }
  return { status: -4, node, lat_e7: 0, lon_e7: 0 };
}
