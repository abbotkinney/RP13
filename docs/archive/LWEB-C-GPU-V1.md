> Archive status: Experimental C-GPU proposal; no physical GPU validation or production activation is claimed.
> This file is retained for project history and design continuity only. It is not
> a normative protocol specification or evidence of production readiness.

# LWeb C-GPU Standard v1
## Resource-oriented compute and rendering interface

**Status:** Version 1 design standard; implementation profile and conformance fixtures are the next phase.  
**Name:** LWeb C-GPU (Compute GPU). “C” means Compute.  
**Scope:** Local compute and rendering across browser and native machine environments.  
**Normative language:** MUST, MUST NOT, SHOULD, and MAY express requirements.

## 1. Purpose

C-GPU defines an LWeb-owned contract for discovering compute capabilities, allocating working memory, describing operations, submitting work, handling completion, and recording verifiable results.

C-GPU is not a fork or rebranding of WebGPU, Dawn, wgpu, Vulkan, or a browser. It is an LWeb abstraction that can be implemented over those systems or over a CPU backend. Implementations remain replaceable.

C-GPU is designed for:
- weak, intermittent, or absent Internet connectivity;
- data-local execution and self-hydrating LWeb resources;
- compact FAX/framebuffer and image workloads;
- topology and map rendering;
- heterogeneous hardware, including phones and small gateways;
- deterministic comparison between reference and accelerated implementations;
- continuous, evidence-based Kaizen improvement.

C-GPU v1 executes workloads locally. It defines a deterministic local reverse-resource scheduling plan, but does not execute remote work or perform machine-to-machine scheduling. Remote execution and federation are explicitly deferred.

## 2. Design invariants

1. **Resource truth stays in LWeb.** C-GPU working memory is disposable and is not a second resource database.
2. **CPU reference stays authoritative.** Every accelerated operation with defined semantics MUST have a CPU reference or independently verifiable expected result.
3. **No transport changes.** C-GPU does not modify RP13's 13-byte frame, add opcodes, or require RP13E.
4. **No network dependency.** A local workload MUST NOT require Internet access to compile, execute, or verify after its required resources are available.
5. **Capability before assumption.** An implementation MUST report actual supported capabilities and limits; it MUST NOT claim a particular physical GPU based only on a “high-performance” preference.
6. **Explicit resource lifetime.** Buffers, textures, pipelines, and devices have bounded lifetimes and defined destruction/recovery behavior.
7. **Honest measurement.** CPU submission time MUST NOT be reported as GPU execution time.
8. **Safe fallback.** Unsupported operations, device loss, allocation failure, or unavailable GPU APIs MUST yield a defined error or a CPU fallback where one exists.
9. **No silent self-modification.** Audit results can recommend changes but cannot rewrite standards, authorize code, or deploy candidates automatically.
10. **No hardware fingerprinting.** Capability records MUST avoid persistent raw adapter identifiers or unnecessary identifying detail.

## 3. Architecture

C-GPU has six logical layers:

- **LWeb workload:** a versioned operation description plus references to input resources.
- **C-GPU API:** stable LWeb-facing types and lifecycle.
- **Scheduler:** selects an execution backend based on correctness, capabilities, memory budget, locality, and measured cost.
- **Backend:** WebGPU, native wgpu/Dawn/Vulkan/Metal/D3D12 implementation, WebGL where suitable, or CPU/WASM.
- **LWeb Resource Engine:** resolves canonical resources and owns persistent content identity/cache policy.
- **Audit and receipt:** records inputs, implementation identity, output identity, equivalence, and measurements.

The backend MUST NOT decide machine identity, peer authorization, RP13 admission, resource authority, or policy. Those remain in their existing LWeb/RP13 layers.

## 4. Core model

### 4.1 ComputeAdapter

Represents one available execution implementation. It exposes:
- backend kind: `webgpu`, `native-wgpu`, `native-dawn`, `webgl`, `cpu`, or another registered implementation;
- feature set;
- resource limits;
- execution tier;
- status and failure reason;
- supported operation/profile identifiers.

A browser adapter MAY request a high-performance device preference. That preference is advisory. The selected adapter's actual limits and features are authoritative.

### 4.2 ComputeDevice

A live execution context created from an adapter and a bounded device descriptor. A device owns backend resources and command submission. Related C-GPU workloads SHOULD share a device when their lifecycle and capability requirements are compatible.

Device loss invalidates backend handles. It MUST NOT invalidate canonical LWeb resources. The scheduler MUST be able to recreate backend resources from verified resource identities.

### 4.3 ComputeBuffer

A bounded region of working memory. A buffer descriptor contains:
- byte length;
- usage flags (storage, uniform, vertex, index, copy-source, copy-destination, readback);
- access policy;
- optional source resource RID/CID;
- alignment requirements.

Buffers are not persistent LWeb resources by default. Persistent input/output content MUST be published through the Resource Engine with a content identity.

A backend MUST validate size, alignment, usage and device limits before allocation. It MUST report allocation failures without silently truncating data.

### 4.4 ComputeTexture

A typed image resource with dimensions, format, usage, mip count and optional source RID/CID. Implementations MUST validate dimensions and format support. Texture contents are working state unless explicitly published as an LWeb resource.

### 4.5 ComputePipeline

A reusable executable operation. It declares:
- stable operation/profile ID and version;
- input and output binding layout;
- shader or implementation identity;
- required features and limits;
- numerical/determinism profile;
- reference implementation identity.

Pipeline compilation failures MUST be observable and MUST NOT leave a partially usable pipeline.

### 4.6 ComputeTask

A bounded unit of work. It declares:
- task ID and operation/profile ID;
- input resource RIDs/CIDs or buffer handles;
- output descriptors;
- dispatch/draw dimensions;
- memory and execution budget;
- priority;
- verification policy;
- cancellation policy.

A task MUST NOT implicitly fetch arbitrary Internet resources. Inputs are resolved through LWeb's resource rules before dispatch.

### 4.7 ComputeReceipt

A receipt records:
- C-GPU schema version;
- task and operation/profile IDs;
- input resource identities;
- backend and implementation version;
- capability profile (privacy-safe);
- output resource CID(s);
- equivalence/verification status;
- timing fields with explicit measurement type;
- bytes uploaded/read back;
- memory allocation high-water mark where available;
- fallback, cancellation, or device-loss events;
- test/workload provenance.

A content digest establishes content consistency, not producer identity or honest execution. Stronger provenance requires a separate identity/signature mechanism.

## 5. Required API lifecycle

An implementation MUST provide equivalent operations for:

1. enumerate adapters;
2. inspect adapter capabilities and limits;
3. create a device;
4. allocate and destroy buffers/textures;
5. compile or select a pipeline;
6. encode and submit a task;
7. await completion or cancellation;
8. read back only explicitly requested output;
9. release resources;
10. report device loss and recover from canonical inputs.

The concrete language binding MAY differ. Browser JavaScript, Rust, C/C++, and other bindings MUST preserve the same observable semantics.

### 5.1 Buffer access and synchronization

The API MUST distinguish host-to-device upload, device execution, device-to-host readback, and device-to-device copies. Implementations MUST make synchronization requirements explicit.

Normal rendering SHOULD keep renderable data GPU-resident. Readback MUST NOT be performed merely to display data already available to the GPU.

Small workloads MAY remain on CPU when dispatch, upload, synchronization, or readback overhead exceeds the expected compute benefit.

### 5.2 Memory and scheduling

Every device and task MUST have bounded memory budgets. The scheduler SHOULD:
- reuse compatible allocations;
- pool buffers by size class;
- separate static and frequently changing data;
- batch small updates;
- upload only dirty ranges where beneficial;
- apply backpressure rather than grow queues without bound;
- prioritize correctness and interactive responsiveness over speculative throughput.

The scheduler MUST be able to choose CPU execution when the GPU path is unavailable, unsupported, or slower for the measured workload.

## 6. Reverse-pointer scheduling and task lifecycle

C-GPU scheduling consumes LWeb resource identities and the Resource Engine's derived reverse-dependency index. The index direction is dependency RID → dependent RID. A changed resource can therefore identify the dependent resource closure and the local tasks that need to be reconsidered.

This is distinct from RP13 `TABLE_PTR` (opcode `0x11`), which remains a geographic anchor reference. C-GPU MUST NOT reinterpret TABLE_PTR, add an RP13 pointer opcode, or put resource locators into RP13 v1 frames.

The v1 planning lifecycle is **POINTER → ECHO → EXECUTE → VERIFY → RECEIPT**:

1. **POINTER:** accept an already-known changed RID/CID and manifest revision from the Resource Engine.
2. **ECHO:** expand the bounded reverse-dependency closure, validate that required input manifests/CIDs are known, and derive affected tasks. Missing or stale inputs block a task; they are not guessed or fetched implicitly.
3. **EXECUTE:** produce a stable topological task order with deterministic tie-breaking. The v1 planner is plan-only; a caller explicitly submits local tasks to the runtime.
4. **VERIFY:** compare outputs using the operation profile and recheck that input revisions/CIDs did not change during execution.
5. **RECEIPT:** record input/output identities, task order, execution backend, result, and state digest.

Task records SHOULD carry stable task IDs, operation versions, input RIDs/CIDs, expected manifest revisions, output RID, explicit task dependencies, memory/dispatch budgets, priority, and cancellation policy. Implementations SHOULD use bounded leases and attempt identifiers to prevent stale or duplicate workers from publishing results. A lease is scheduling coordination, not identity or authorization. A result MUST NOT be published if its input state digest no longer matches the state used for execution.

Reverse-index updates and manifest publication SHOULD be atomic. The current Resource Engine candidate maintains an in-memory derived reverse dependency set; it does not yet provide durable atomic index updates, invalidation scheduling, or remote dependency hydration. C-GPU v1 does not claim those capabilities.

## 7. Determinism and verification profiles

C-GPU distinguishes three result profiles:

- **BITWISE:** output bytes MUST match the reference exactly. Required for binary protocol transforms, bit-packed FAX reconstruction, indexing and other integer-defined operations.
- **NUMERIC-BOUNDED:** output may differ within an explicitly declared tolerance. The tolerance, data type, and comparison method MUST be part of the operation profile.
- **VISUAL:** output is judged by a declared image comparison rule; it MUST NOT be used to validate protocol state or machine authorization.

RP13 frame parsing, peer attribution, lease checks, admission, authorization, and state-transition decisions MUST remain in the canonical protocol engine. C-GPU may accelerate pure transformations only after admission. A shader MUST NOT become the authority for protocol acceptance.

## 8. Initial standard operation profiles

C-GPU v1 defines these initial profiles:

| Profile ID | Purpose | Required result profile |
|---|---|---|
| `lweb.copy.v1` | bounded buffer copy | BITWISE |
| `lweb.xor-bytes.v1` | bytewise XOR transform | BITWISE |
| `lweb.fax-xor-rows-80x60.v1` | apply already-admitted 80-pixel FAX rows to a 600-byte framebuffer | BITWISE |
| `lweb.rgba8-upload.v1` | upload a verified image resource to a texture | BITWISE for stored texels |
| `lweb.map-scene-v1` | render canonical node/edge scene records | VISUAL |
| `lweb.tile-compose-v1` | compose cached map/resource tiles | VISUAL |

The FAX profile MUST receive already-admitted rows with a trusted peer/resource context. It MUST NOT parse RP13 frames or infer sender identity. Duplicate suppression, missing-row tracking, baseline validation, transfer completion and receipts remain host/resource-layer responsibilities.

The 80x60 1-bit framebuffer is 600 bytes. A GPU implementation MUST NOT be assumed faster for this workload. It SHOULD batch with other GPU-resident visual work or use the CPU reference when that is cheaper.

## 9. Backend profiles

### 8.1 Browser WebGPU
Uses the browser WebGPU API. Adapter preference is advisory; actual features and limits MUST be inspected. WebGPU absence or device failure MUST not prevent the topology map from functioning through its CPU renderer.

### 8.2 Native GPU
May use wgpu, Dawn, Vulkan, Metal, D3D12 or another implementation. Backend-specific code MUST remain behind the C-GPU contract. Native execution does not imply a browser dependency.

### 8.3 CPU reference
A portable CPU implementation is mandatory for every v1 operation profile that claims BITWISE semantics. It is the oracle for conformance and the fallback for devices without acceleration.

### 8.4 WebGL
May be used for rendering compatibility. It is not a substitute for general compute capabilities and MUST NOT claim support for compute profiles it cannot implement correctly.

## 10. Kaizen audit protocol

Every optimization proposal MUST state:
- observed bottleneck and workload;
- baseline implementation revision;
- one bounded change hypothesis;
- expected improvement;
- correctness invariants;
- memory, power, and transfer budgets;
- device classes expected to benefit.

An audit run MUST record warm-up count, sample count, median, p95 and spread where timing resolution permits. It MUST distinguish:
- CPU encoding/submission time;
- queue completion/end-to-end time;
- GPU timestamp time, only when supported and actually measured;
- upload and readback bytes;
- allocation and cache metrics.

A candidate is not an improvement unless it passes correctness, fallback, memory-budget and declared performance criteria. A performance win cannot override a correctness failure. No audit receipt automatically promotes or deploys code.

## 11. Security and isolation

C-GPU v1 is not an authorization system. Workloads MUST be locally admitted by the host/application policy before execution. Untrusted workloads MUST have bounded input sizes, dispatch dimensions, memory budgets and execution/cancellation policy.

GPU buffers and textures MUST NOT be treated as secure storage. Sensitive data should not be copied to shared or remote compute without explicit policy. Device and driver errors MUST be surfaced without leaking unnecessary host details.

## 12. Compatibility and versioning

C-GPU has its own version independent of RP13, RP13E, WebGPU and backend versions. Unknown optional capability fields may be ignored. Unknown required operation/profile IDs MUST be rejected as unsupported; they MUST NOT be guessed.

Version 1 does not define:
- remote GPU execution or distributed scheduling;
- a shader distribution marketplace;
- automatic self-modifying code;
- a new RP13 opcode or wire envelope;
- a mandatory WebGPU dependency;
- a browser implementation or browser fork;
- a universal binary shader format.

## 13. Minimum conformance suite

An implementation claiming C-GPU v1 conformance MUST test:
1. adapter enumeration and unavailable-adapter behavior;
2. capability and limit reporting;
3. buffer size, alignment, usage and out-of-memory failures;
4. pipeline compile failure and device loss;
5. buffer upload/copy/readback semantics;
6. BITWISE parity for copy, XOR and FAX row profiles;
7. CPU fallback equivalence;
8. bounded queue/backpressure and cancellation;
9. resource rehydration after device loss;
10. receipt accuracy, including truthful timing labels;
11. offline execution after input resources are locally available;
12. no changes to RP13 frame length, opcodes, or admission semantics.

## 14. Implementation guidance

C-GPU is an interface and conformance standard first. The first implementation SHOULD be a small CPU reference plus one optional browser WebGPU backend and deterministic reverse-schedule planner. A native Dawn interoperability harness is a subsequent independent test target, not a dependency of the LWeb browser or Resource Engine. The first code slice implements CPU copy/XOR/FAX semantics, a browser WebGPU buffer/XOR/FAX path, and a plan-only reverse-resource scheduler; map-scene GPU rendering and Dawn are not yet implemented.

Do not vendor Dawn, wgpu, Vulkan drivers, or a browser into the core LWeb repository merely to claim support. Any future code reuse MUST be preceded by per-file license, dependency, notice, and provenance review.

## 15. Design summary

C-GPU makes compute a local, resource-aware, measurable capability of LWeb machines. It borrows proven execution mechanisms from existing GPU ecosystems while keeping LWeb's resource identity, workload semantics, verification, offline behavior and Kaizen records under LWeb's own standard.

**The GPU is an execution resource. LWeb owns the work description, resource truth, verification contract and improvement history.**
