> Archive status: Experimental architecture decision; candidate code remains unintegrated pending concurrency, lifecycle, and scheduler hardening.
> This file is retained for project history and design continuity only. It is not
> a normative protocol specification or evidence of production readiness.

# LWeb C-GPU v1 — Independent Design Decision Audit

**Decision record:** C-GPU-ADR-0001  
**Status:** Accepted as the v1 design direction; implementation remains gated by conformance work.  
**Independent review role:** adversarial architecture review, separate from the proposal that created the standard.

## 1. Decision under review

Proposal: create an LWeb-owned compute and rendering interface, backed by replaceable CPU, browser WebGPU, and native GPU implementations. Use Dawn as an external native interoperability target. Keep the Resource Engine and RP13 semantics authoritative.

The name selected is **LWeb C-GPU**, where C means Compute. The existing project vocabulary already uses **CHIRP** for *Chirp Handshake Identity Rights & Permissions*. Calling this standard “CHIRP GPU” would overload an established security/identity term and create avoidable ambiguity. C-GPU is shorter, descriptive, and does not collide with CHIRP.

## 2. Independent decision

**ACCEPT, with boundaries.**

This is the right direction because it separates the LWeb-owned contract from the GPU implementation. It allows LWeb to study and reuse eligible backend code without becoming a Dawn fork, a wgpu fork, or a browser project.

Dawn is suitable as a native comparison implementation and interoperability target. It is not an independent browser, and Chrome's WebGPU implementation is based on Dawn; therefore Chrome-versus-Dawn is primarily a browser/native integration comparison, not two fully independent GPU implementations. A later Firefox/wgpu comparison provides a more independent implementation path.

## 3. Alternatives considered

| Option | Decision | Reason |
|---|---|---|
| Make WebGPU itself the LWeb standard | Reject | Ties LWeb semantics and lifecycle to a browser API; does not express resource hydration, receipts or weak-network locality. |
| Fork Dawn and rename it | Reject | Large maintenance burden; inherits implementation assumptions; does not create LWeb resource semantics. |
| Fork wgpu and rename it | Reject | Same problem; premature ownership of low-level GPU backend complexity. |
| Build a new hardware driver/runtime from scratch | Reject | Excessive scope; duplicates years of driver and API work. |
| LWeb-owned contract with replaceable backends | Accept | Owns LWeb semantics while reusing proven execution layers. |
| Use GPU for all FAX operations | Reject | The 600-byte 80x60 framebuffer is too small to justify a GPU dispatch by itself. |
| Make GPU optional and CPU authoritative | Accept | Preserves correctness, low-end support and offline operation. |

## 4. Adversarial findings and required controls

### A. “Best GPU” cannot be guaranteed by an API preference
A high-performance adapter request is advisory. Browser and operating system policy select the actual adapter. The implementation must inspect actual features and limits and record a privacy-safe capability profile. Do not claim a discrete GPU without evidence.

### B. A second abstraction can become needless complexity
C-GPU must not mirror every WebGPU object one-for-one without a reason. Its API should expose only the LWeb concepts needed for resource-backed tasks, bounded memory, completion, verification and receipts. Backend-specific details stay inside adapters.

### C. GPU acceleration may make small workloads slower
A 600-byte FAX row operation is a CPU task unless it can be fused into already-resident GPU work. The scheduler needs measured crossover thresholds per workload/device class. “GPU active” is not a success metric.

### D. Determinism needs explicit classes
Bitwise equality is appropriate for binary FAX and XOR. Floating-point rendering may not be bitwise identical across devices. C-GPU therefore defines BITWISE, NUMERIC-BOUNDED and VISUAL profiles. Visual output must never decide protocol correctness.

### E. Device memory is not persistent storage
GPU buffers are disposable working memory. Device loss must rebuild from verified LWeb resource identities. The browser or native backend must not become a second resource database.

### F. Dawn is not a separate browser
Dawn is a WebGPU implementation used by Chromium. A native Dawn harness is useful for portability and native integration, but Chrome-versus-Dawn does not establish implementation independence. Add a wgpu-backed Firefox path when practical.

### G. Licensing is per component and dependency
No third-party source is copied into this v1 standard. Dawn, wgpu, Vello, Filament, SwiftShader and Mesa remain study targets. Before any code is reused, record repository revision, file paths, SPDX/license identifier, copyright notices, dependency licenses, modifications and required attribution. Project-level license labels do not automatically cover every dependency or file.

### H. Reverse pointers are not RP13 TABLE_PTR
The repository's `tests/test_reverse_pointer.py` currently tests the RP13 TABLE_PTR anchor codec; it does not test a reverse resource scheduler. The Resource Engine does maintain an in-memory `reverse_dependencies` index from dependency RID to dependent RID, but it has no durable invalidation process, atomic reverse-index transaction, or task scheduler. C-GPU must keep these layers distinct. The first implementation adds a bounded, deterministic, plan-only dependency closure and topological task order. It must not imply that tasks are automatically executed or that remote resources are hydrated.

### I. Existing map GPU renderer is not ready to become the C-GPU backend
`lweb/map/map-gpu-renderer.js` imports `LWebGPUContext` from a remote `raw.githack.com` URL. This introduces a runtime network dependency and an external code supply-chain boundary that conflicts with LWeb offline-first requirements. The renderer also uploads complete node/edge buffers on each render, uses fixed-capacity allocations, and has no demonstrated GPU timing or dirty-range path. Keep it disabled as a legacy experiment until it is ported to a local C-GPU backend and measured. Do not load its remote runtime in the core map.

### J. Scheduler execution can race resource changes
A reverse schedule based only on RID reachability is insufficient. Before publication, the runtime must recheck the exact input CIDs and manifest revisions used to build the task. Use bounded leases/attempt IDs for worker coordination, and reject stale outputs. A lease does not authenticate a worker or authorize resource publication.

### K. Security is not supplied by GPU execution
GPU output hashes do not prove who computed the result or that execution was honest. Identity, authorization, provenance and signed receipts belong to separate LWeb security/governance layers. Untrusted tasks require strict memory, dispatch and cancellation budgets.

## 5. Reverse-pointer and system-spectrum review

The independent review considered protocol compatibility; resource identity and reverse dependencies; schedule determinism; race conditions and stale manifests; offline/locality assumptions; CPU/GPU crossover; browser/native portability; memory and queue exhaustion; thermal and battery limits on phones; timing accuracy; device loss; privacy and hardware fingerprinting; untrusted shader/task execution; licensing and supply-chain boundaries; maintainability; observability; and whether the map remains usable without GPU support.

The design passes only with these constraints: no remote compute in v1, no implicit network hydration, no GPU authority over RP13 admission, bounded work/memory/queues, CPU reference parity, explicit input-state revalidation, and no external runtime script in the local map.

## 6. Required v1 implementation gates

1. Write a CPU reference for every initial BITWISE operation profile.
2. Create golden fixtures for buffer copy, XOR, and the 80x60 FAX framebuffer.
3. Implement the C-GPU interface without changing RP13 or RP13E.
4. Add one browser WebGPU adapter and keep the existing CPU map path working.
5. Keep the existing map GPU renderer disabled until its remote runtime import is removed and it uses the local C-GPU contract.
6. Build a native Dawn interoperability harness that consumes the same workload fixtures.
7. Verify outputs and receipt fields across both environments.
8. Measure end-to-end latency, upload/readback bytes, memory and fallback behavior.
9. Do not integrate GPU semantic decoding of RP13 headers or admission decisions.
10. Do not vendor third-party GPU source until the separate code/license audit is complete.
11. Do not enable remote machine execution in v1.

## 7. Promotion rule

C-GPU v1 becomes an implemented and conformant standard only after the minimum conformance suite passes on the CPU reference and at least one accelerated backend. Native Dawn interoperability is an additional implementation check, not a substitute for browser testing. Real hardware and browser testing must be reported separately from unit tests and software-only CI.

## 8. Final independent verdict

The proposal is accepted because it creates a stable LWeb-owned boundary without pretending that LWeb needs to reinvent GPU drivers. The design should remain deliberately smaller than WebGPU: resource-aware workloads, explicit memory and execution bounds, backend selection, deterministic verification, offline behavior and receipts.

**Keep C-GPU as the standard. Keep Dawn as an external implementation target. Keep the LWeb Resource Engine as the source of resource truth. Keep RP13 unchanged.**
