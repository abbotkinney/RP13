> Archive status: Historical licensing research; not legal advice and not a production approval.
> This file is retained for project history and design continuity only. It is not
> a normative protocol specification or evidence of production readiness.

# C-GPU v1 Source and License Study Plan

This inventory is a study plan, not permission to copy whole repositories. No third-party implementation source is vendored by C-GPU v1.

| Project | What to inspect | Initial license posture | LWeb use |
|---|---|---|---|
| Dawn | adapter/device lifecycle, validation, resource tracking, command submission, Tint integration | BSD-3-Clause project; audit individual dependencies and notices | Native interoperability harness and architecture study |
| wgpu | public API/core/HAL separation, buffer lifecycle, mapping, backend abstraction | MIT OR Apache-2.0; preserve selected license and notices | Possible native backend, not a required fork |
| Vello | 2D scene representation, tile renderer, compositing, batching | MIT OR Apache-2.0; audit dependencies | Map/FAX rendering techniques |
| Filament | mobile resource lifecycle, render graph, material and frame scheduling | Apache-2.0 project; audit dependencies | Mobile performance study |
| SwiftShader | software Vulkan execution and correctness fallback | Apache-2.0 project; audit dependencies | Optional software interoperability/reference environment |
| Mesa | hardware driver interfaces, capability discovery, memory and backend diversity | Mixed licenses, file-by-file review required | Driver behavior research; no bulk copying |

## Required provenance record for any reused code

Before copying or adapting any source file, record:
- upstream repository and immutable commit;
- original path and new LWeb path;
- SPDX license identifier and copyright header;
- required NOTICE/attribution text;
- dependency and transitive license review;
- modifications made by LWeb;
- reason for reuse instead of a clean implementation;
- tests proving the adapted code still satisfies C-GPU semantics.

Do not copy generated files, vendored dependencies, shader compiler outputs, or files with unclear provenance until their origin and license are resolved.

## Study order

1. Dawn: native/browser boundary, validation, command and resource lifecycle.
2. wgpu: API/core/backend separation and resource tracking.
3. Vello: efficient 2D rendering, tiles and compositing.
4. Filament: mobile GPU constraints and resource scheduling.
5. SwiftShader: CPU execution/fallback behavior.
6. Mesa: real driver diversity and capability reporting.

The first prototype should implement the smallest C-GPU surface over the existing CPU reference and browser WebGPU. Dawn is an external native test target, not a dependency pulled into the browser.
