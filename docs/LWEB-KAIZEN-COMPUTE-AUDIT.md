# LWeb Kaizen Compute and GPU Audit

**Status:** architecture and implementation audit; not a claim of completed GPU integration  
**Scope:** RP13/RP13E, LWeb Resource Engine, LWeb topology/map, browser compute, FAX/framebuffer, and offline operation  
**Wire policy:** no RP13 opcode or 13-byte frame changes are proposed here.

## 1. Objective

LWeb should continuously inspect and improve its own implementation using LWeb concepts: canonical resource identity, deterministic records, evidence, capability descriptions, verification, and receipts.

This is not an AI that rewrites or deploys itself. It is an internal, evidence-driven engineering loop. It may measure implementations, compare candidates, recommend an improvement, and produce a verifiable record. Promotion remains an explicit engineering decision.

The performance objective is **the best available local compute path on each machine**, with a high-performance GPU path when exposed, while retaining a correct CPU path and remaining useful on weak or absent Internet connections.

## 2. Repository audit: current facts and integration hazards

### 2.1 The GPU work is split across different histories

- PR #6 is merged into `main`. It adds a legacy RP13 receiver WebGPU compute path, a persistent GPU-resident 80x60 XOR framebuffer, GPU-rendered anchors/peers, and CPU fallback.
- PR #12 is still a draft on `feat/rp13-gpu-map-tiles-v1`. It adds GPU texture upload and rendering for visible raster tiles.
- The canonical LWeb Resource Engine and topology work is on `integration/unified-rp13-engine-v1`, represented by draft PR #19.
- At the time of this audit, GitHub reports that integration branch as 392 commits ahead and 81 behind `main`. The histories are diverged. No automatic merge or force update is authorized by this document.

**Consequence:** no single reviewed branch currently proves that canonical RP13 v1, LWeb Resource Engine, topology map, PR #6 GPU receiver, and PR #12 GPU tile renderer work together. They must be reconciled deliberately.

### 2.2 Critical protocol-semantic mismatch

The GPU receiver currently on `main` uses the legacy four-bit header interpretation:

- `mode = frame[0] >> 4`
- `node = frame[0] & 0x0f`

The canonical codec on `integration/unified-rp13-engine-v1` defines byte zero as:

- version in bits 7..6
- opcode in bits 5..0

Its operations include `HELLO 0x01`, `KEYFRAME 0x10`, `TABLE_PTR 0x11`, and `FAX_DELTA 0x12`; node identity is carried in operation payloads or trusted transport context, not in the low nibble of byte zero.

Therefore the existing PR #6 shader is **not a drop-in canonical RP13 v1 decoder**. For example, interpreting the high nibble of canonical `0x12` as a legacy mode is not equivalent to parsing opcode `0x12`. Do not merge the shader into the canonical engine as though these formats were identical.

**Required design:** the canonical CPU engine remains the admission and semantic authority. GPU kernels may accelerate pure, already-admitted transformations and presentation. Any GPU semantic kernel must have fixtures proving byte-for-byte and state-for-state parity with the canonical CPU implementation.

### 2.3 Existing LWeb GPU renderer is not yet the map's active renderer

The unified branch contains `lweb/map/map-gpu-renderer.js` and a 32-byte scene ABI. The current `map-view.js` does not import or invoke that renderer. The renderer imports `LWebGPUContext` from a remote `raw.githack.com` URL.

That remote runtime import conflicts with the offline-first and self-contained deployment goal. It also means the renderer is not presently a verified, self-contained part of the topology browser.

**Required design:** vendor or implement the minimal runtime inside the repository after auditing its ownership and dependencies; do not make the map depend on a CDN or remote code host.

### 2.4 PR #12 tile renderer audit

The draft tile renderer has useful foundations: GPU textures, visible-tile-only requests, a CPU fallback, shader compilation diagnostics, and resource cleanup.

The code also exposes optimization opportunities:

- It creates a new vertex buffer for each render instead of reusing a capacity-managed buffer.
- It issues one draw call and bind-group switch per tile; this is a reasonable first implementation but not the final batching strategy.
- Its `drawCalls` counter accumulates across renders, so it is a lifetime total, not a per-frame measure.
- Its `lastRenderMs` measures CPU-side encoding/submission work, not isolated GPU execution time.
- Its texture cache eviction is insertion-order based rather than a true least-recently-used policy.
- It depends on an external raster tile source by default. This cannot be the only map mode for weak or absent Internet.

These are audit findings, not reasons to discard the work.

## 3. LWeb compute architecture

### 3.1 Authority boundaries

1. **RP13/RP13E engine:** validates frames, identity context, leases, prerequisites, and state transitions.
2. **LWeb Resource Engine:** owns canonical resource names, resource IDs, content IDs, manifests, resolution, and cache policy.
3. **LWeb topology runtime:** projects admitted machine state, links, observations, and resource references.
4. **Compute scheduler:** selects CPU worker, GPU compute, or GPU render work according to capability and measured workload.
5. **Renderer:** displays a projection. It is never the authority for machine identity, authorization, or resource truth.
6. **Audit engine:** measures and verifies candidate implementations; it cannot silently mutate protocol standards or deploy code.

### 3.2 GPU selection

Request a high-performance adapter first where the browser exposes one. Treat the result as a request, not a guarantee that a discrete GPU was selected. Inspect supported features and limits, request only the optional features actually needed, and retain a fallback if adapter/device creation fails.

Use one shared WebGPU device/context for the map's compatible compute and render subsystems where practical. Avoid creating separate devices for the FAX renderer, map renderer, and tile renderer without measured justification.

The capability profile should record coarse execution facts (WebGPU available, supported feature set, usable limits, renderer tier, and failure state). Do not persist raw adapter identifiers or create a hardware-fingerprinting database.

### 3.3 GPU-resident design

- Keep long-lived anchors, node/edge scene data, peer state, and active framebuffer textures/buffers resident on the GPU when subsequent work is also GPU-side.
- Reuse pipelines, bind-group layouts, bind groups where their resources are stable, command encoders, and capacity-managed buffers.
- Batch small frame and scene updates.
- Upload only changed ranges where the API and layout make that efficient.
- Separate static data from frequently changing data.
- Use instancing for repeated markers and symbols.
- Use render bundles for stable draw sequences when profiling shows command submission is material.
- Use compute culling and indirect drawing only after scene size makes CPU culling or draw submission a measured bottleneck.
- Use texture arrays or atlases for tile/resource imagery when they reduce bind-group changes and draw overhead.
- Use a real LRU or explicitly documented cache policy with byte budgets, not an unbounded texture map.
- Rebuild GPU resources from canonical resource IDs and verified content after device loss.

No framebuffer readback is needed merely to display a GPU-resident framebuffer. Readback should be an explicit audit/export operation, not part of the normal render loop.

### 3.4 CPU and worker design

Workers handle decoding, manifest validation, resource hydration, spatial indexing, and preparation of scene updates. Use transferable ArrayBuffers for ownership transfer. Introduce SharedArrayBuffer only when profiling proves it valuable and deployment can satisfy cross-origin-isolation requirements.

The main UI thread should handle input and presentation coordination, not large decode or hydration loops.

GPU compute is not automatically faster for small workloads. A 600-byte framebuffer XOR is too small to justify a GPU round trip by itself. Keep it on the CPU unless the framebuffer is already resident on the GPU for subsequent rendering or a larger batch demonstrates a net benefit.

## 4. Weak-network design: move computation to the edge

The browser/host should do more local work so the network carries less:

- Send compact RP13 frames unchanged.
- Reuse locally cached resources by canonical RID/CID.
- Send manifests and missing-resource requests rather than retransmitting known content.
- Hydrate lazily and only for visible/selected resources.
- Use deltas against a verified baseline where the application protocol supports them.
- Coalesce superseded topology updates; preserve the newest valid snapshot and revision.
- Keep transport backpressure bounded.
- Store-and-forward verified resources when a path is unavailable.
- Do not make remote raster map tiles a prerequisite for the topology view.
- Reconstruct the browser view from a verified snapshot and the resources needed for that view.

The GPU is a local compute asset. It does not compensate for unreliable transfer semantics. FAX reliability, duplicate detection, missing-row detection, baseline identity, and completion receipts remain host/resource-layer responsibilities.

## 5. FAX and framebuffer rules

The canonical FAX_DELTA frame remains 13 bytes. No new opcode is required for the compute work described here.

- The canonical engine validates peer lease and transport-side attribution before applying a row.
- The host tracks baseline identity and transfer completeness outside the fixed wire frame.
- Duplicate XOR application is unsafe because applying the same row twice toggles it back. Duplicate suppression must happen before applying a duplicate.
- Missing rows must be detected; a partially reconstructed image must not be represented as complete.
- A completed framebuffer becomes an LWeb resource with a content identity.
- A receipt confirms the reconstructed content digest. A digest proves content consistency, not sender identity.
- The topology map references the framebuffer resource and its revision/digest. It does not maintain a second framebuffer database.
- Browser rendering may use Canvas or WebGPU. Both must display the same canonical resource.

## 6. LWeb self-audit records

The audit system uses ordinary LWeb resources and deterministic local tables. It does not add an RP13 wire opcode.

An audit run should record:

- audit schema/version and workload ID;
- target component and implementation revision;
- input resource RID/CID and fixture/profile identity;
- CPU reference implementation identity;
- candidate implementation identity (CPU, worker, WebGL, or WebGPU);
- output content digest and equivalence result;
- capability tier and required feature set;
- warm-up count, sample count, median, p95, and spread;
- end-to-end latency and separately identified CPU/GPU timing where available;
- buffer/texture allocation and upload-byte counts;
- cache hit/miss/eviction counts;
- fallback and device-loss results;
- test result references and provenance.

Do not label CPU time around `queue.submit()` as GPU execution time. It measures JavaScript encoding/submission overhead. Use timestamp queries only when supported and enabled; otherwise label queue-completion or end-to-end timings accurately. Timing APIs may be reduced for privacy, so the audit must tolerate coarse or unavailable GPU timings.

### 6.1 Improvement proposal

Every optimization starts with a falsifiable hypothesis:

- what bottleneck was observed;
- which one variable is changing;
- what improvement is expected;
- what correctness properties must remain invariant;
- what memory, power, and network budgets apply;
- which devices/workloads are expected to benefit.

### 6.2 Verification receipt

A candidate can be marked improved only when:

1. canonical CPU reference and candidate produce equivalent outputs;
2. RP13 conformance and semantic tests pass;
3. deterministic fixtures reproduce the result;
4. fallback behavior passes;
5. device-loss/recovery behavior passes where applicable;
6. memory and upload budgets remain within limits;
7. the performance distribution improves on the declared workload/device class without material regression elsewhere.

A performance win cannot override a correctness failure. A GPU result cannot authorize a protocol change. No audit result automatically deploys code.

## 7. Kaizen loop

The internal loop is:

1. **Observe:** collect real workload and failure evidence.
2. **Baseline:** run a versioned deterministic workload on the current implementation.
3. **Hypothesize:** create one bounded improvement proposal.
4. **Change:** modify one variable at a time where practical.
5. **Verify:** compare output against the CPU oracle and conformance fixtures.
6. **Measure:** repeat enough samples to compare median, p95, spread, memory, and bytes moved.
7. **Decide:** accept, reject, or keep as an experiment.
8. **Record:** write a content-addressed audit result and verification receipt.
9. **Repeat:** choose the next largest evidenced bottleneck.

The audit history itself becomes a resource graph: workload → baseline → proposal → candidate → verification → receipt. This is LWeb using its own resource model to improve its own implementation.

## 8. Benchmark suite

Use fixed, versioned workloads and preserve input/output fixtures:

- RP13 canonical decode and admission fixtures for every opcode.
- FAX 80x60 baseline plus sparse, dense, duplicate, missing, and reordered row cases.
- Topology scenes with 100, 1,000, and 10,000 nodes and varying edge density.
- Static scenes and continuously changing scenes.
- Resource hydration with cold cache, warm cache, partial cache, and interrupted transfer.
- Tile scenes with cached, uncached, offline, and mixed tile availability.
- Device-loss and CPU fallback scenarios.

For each run, keep browser version, workload, viewport, power mode, and device class stable. Warm up, repeat measurements, compare distributions, and verify output equivalence. A microbenchmark win is not an end-to-end win until the complete map/resource workload confirms it.

## 9. Implementation order

1. Reconcile the branch histories without force-pushing or discarding either line of work.
2. Make the canonical RP13 CPU engine the oracle for all GPU semantic work.
3. Port only pure, proven transformations to GPU; do not port identity, lease, authorization, or admission policy into shaders.
4. Integrate the LWeb topology framebuffer projection and browser inspector.
5. Replace the map renderer's remote runtime dependency with a repository-owned runtime.
6. Bring the PR #12 GPU tile layer into the same shared device/resource lifecycle, then improve buffer reuse, batching, cache policy, and offline behavior.
7. Add the self-audit workload runner and content-addressed audit/receipt records.
8. Benchmark on desktop and low-end/mobile browser classes; retain CPU fallback as a first-class path.

## 10. Completion definition

The GPU system is not complete because a status label says “WebGPU active.” It is complete when:

- canonical RP13 semantics remain unchanged and pass conformance;
- CPU and GPU paths produce equivalent verified outputs;
- the map, FAX framebuffer, and tile layer share a coherent resource/device lifecycle;
- no external runtime dependency is required to open the local topology map;
- offline topology remains usable without raster tiles or Internet;
- device loss returns to a correct CPU path and can rehydrate GPU resources;
- the audit reports honest timings, memory, cache, and bytes moved;
- repeated Kaizen runs demonstrate measurable improvement on named workloads.

**Design decision:** build the best available local GPU path, not a GPU-only system. LWeb's strength is that the same resource and verification standards work across a workstation, a phone, a LoRa gateway, and a very small machine.
