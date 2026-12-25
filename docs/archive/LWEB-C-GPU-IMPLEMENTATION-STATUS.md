> Archive status: Experimental candidate; no GPU hardware validation and code is not integrated.
> This file is retained for project history and design continuity only. It is not
> a normative protocol specification or evidence of production readiness.

# C-GPU v1 Implementation Status

**Status date:** 2026-12-17  
**Branch:** `feat/lweb-cgpu-v1-standard`  
**PR:** #20 (draft; not merged)

## Implemented in this candidate

- `cgpu-core.js`: operation identifiers, input normalization, CPU reference semantics, byte equality, and diagnostic receipt construction.
- `cgpu-cpu.js`: CPU backend for copy, XOR, and FAX framebuffer row transforms.
- `cgpu-webgpu.js`: optional browser WebGPU adapter with device discovery, capability reporting, buffer copy, XOR/FAX compute dispatch, bounded temporary allocations, and device-loss status.
- `cgpu-runtime.js`: backend selection, automatic CPU/GPU crossover threshold, CPU fallback, and default bitwise comparison of GPU output against CPU reference.
- `cgpu-schedule.js`: validates full SHA-256 RIDs, performs bounded reverse-resource dependency expansion, computes deterministic task-DAG order, and blocks plans when required input RIDs are unavailable. It is explicitly plan-only.
- `tests/cgpu.test.js`: CPU operation, FAX boundary, duplicate row, receipt, reverse dependency, task ordering, cycle and schedule-bound tests.
- CI runs the C-GPU tests separately from the existing map tests.

## Reverse-pointer relationship

The planner accepts a normalized reverse index with edges from dependency RID to dependent RID. The Resource Engine currently maintains an in-memory `reverse_dependencies` mapping with this direction. An integration adapter is still required to pass a stable snapshot into the planner.

This is not RP13 `TABLE_PTR`; that opcode remains a geographic anchor pointer. The planner does not fetch resources, execute remote tasks, or mutate Resource Engine state.

## Not yet implemented or verified

- Browser WebGPU execution on physical hardware.
- Native Dawn harness and cross-backend conformance.
- GPU map-scene renderer integration.
- FAX transport reliability, duplicate history across frames, transfer receipts or custody.
- Durable reverse-index transactions, invalidation event stream, and task leases.
- Persistent GPU resource cache, dirty-range map uploads, and GPU timestamp benchmarking.
- Production policy/identity authorization for task publication.

## Known compatibility boundary

The existing `lweb/map/map-gpu-renderer.js` imports an external runtime from `raw.githack.com`. It is not part of this C-GPU implementation and must remain disabled/unactivated until replaced by a local adapter. LWeb map CPU/SVG presentation remains the fallback and source of truth.

## Validation policy

GitHub Actions must pass the C-GPU test step on the latest branch head before the implementation slice is treated as software-validated. CI cannot establish physical GPU correctness or performance. Browser, native Dawn and real hardware results must be reported separately.
