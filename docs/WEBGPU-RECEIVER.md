# RP13 WebGPU receiver milestone

This branch adds an opt-in browser receiver under `webgpu/` without changing the wire protocol, generated anchor table, live bridge, or existing Canvas 2D reference viewer.

## What is implemented

- `webgpu/rp13-webgpu.js`: WGSL compute pipeline for batched mode 0x1 absolute keyframes, mode 0x2 reverse-pointer frames, and mode 0x3 80-bit XOR scanlines. The shared anchor table is uploaded once as a read-only storage buffer; the 80×60 framebuffer remains resident in a GPU atomic storage buffer between batches.
- Fixed 13-byte input validation occurs before GPU upload. The shader validates anchor bounds and reconstructed coordinate ranges and returns explicit status codes.
- `resolveCPU()` provides a deterministic CPU reference path using the same byte order and coordinate semantics.
- `webgpu/index.html`: local 256-frame demonstration and simple live-position plot using the existing `anchors.js`.

## Deliberate scope boundary

The existing root `index.html` remains the reference transport/reference implementation for live WebSocket and USB-serial input. The WebGPU page demonstrates GPU compute for all three defined modes, including atomic XOR into an 80×60 bit-packed framebuffer. The framebuffer is read back for the demo's Canvas 2D display; a fully GPU-resident render pipeline, live transport wiring, GPU-side authentication, and production-scale performance are not claimed.

## Run

Serve the repository from localhost or HTTPS, then open `/webgpu/`. WebGPU is optional; unsupported browsers retain the CPU reference path. Do not open the page as `file://`.

## Status

Implemented source; hardware/browser execution and performance measurements are not asserted by this commit. Run `python3 -m unittest discover -s tests -v` and `node --test tests-js/` plus browser/WGSL conformance tests before production use.
