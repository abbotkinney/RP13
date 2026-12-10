# RP13 WebGPU receiver milestone

This branch adds an opt-in browser receiver under `webgpu/` without changing the wire protocol, generated anchor table, live bridge, or existing Canvas 2D reference viewer.

## What is implemented

- `webgpu/rp13-webgpu.js`: WGSL compute pipeline for batched mode 0x1 absolute keyframes and mode 0x2 reverse-pointer frames. The shared anchor table is uploaded once as a read-only storage buffer.
- Fixed 13-byte input validation occurs before GPU upload. The shader validates anchor bounds and reconstructed coordinate ranges and returns explicit status codes.
- `resolveCPU()` provides a deterministic CPU reference path using the same byte order and coordinate semantics.
- `webgpu/index.html`: local 256-frame demonstration and simple live-position plot using the existing `anchors.js`.

## Deliberate scope boundary

The existing `index.html` remains the reference implementation for mode 0x3 XOR scanlines and live WebSocket/USB-serial transport. This first GPU increment does not claim GPU scanline support, GPU-side authentication, or production-scale performance. It isolates batch location resolution first. The next increment can add a GPU framebuffer and render pipeline after cross-browser conformance tests.

## Run

Serve the repository from localhost or HTTPS, then open `/webgpu/`. WebGPU is optional; unsupported browsers retain the CPU reference path. Do not open the page as `file://`.

## Status

Implemented source; hardware/browser execution and performance measurements are not asserted by this commit. Run the existing Python and JavaScript test suites plus browser conformance tests before production use.
