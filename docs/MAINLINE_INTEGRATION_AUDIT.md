# RP13 mainline integration audit

**Snapshot:** 2026-12-25  
**Canonical repository:** `abbotkinney/RP13`  
**Canonical branch:** `main`

This is a point-in-time integration ledger, not a claim that the repository is fully consolidated. All reviewed work in this ledger is within the same RP13 repository. No replacement repository was created.

## Merged into main

| PR | Scope | Evidence |
|---|---|---|
| #40 | L-Web Node SDK, topology/resource client, docs, regression coverage | PR checks passed before merge |
| #42 | Host deployment, bus lifecycle, graceful shutdown, WebSocket cleanup, UDP-port isolation | Python protocol suite and all three PlatformIO firmware builds passed on the PR head; post-merge main checks were still running at this snapshot |
| #49 | Host-node bootstrap scripts, safe anchor builder, and regression tests | All PR checks passed before merge |
| #52 | Aggregate-only R-LINK public status panels and browser/request-boundary tests | Python conformance, Android build, NixOS, Rust, and all three PlatformIO firmware targets passed before merge |

## Active integration work

| PR | Scope | Current gate |
|---|---|---|
| #51 | RFC and design-document recovery, draft vectors, resource specifications, research corpus, compatibility tests | CI must regenerate and replay draft vectors; no hardware validation claimed |
| #53 | MNP resource reverse-pointer projection | Rebased on current main; idempotency, latest-revision, and node-ID/RID/CID/revision integrity regressions added; CI pending |
| #54 | Android BLE permission callback hardening | Empty callback results no longer imply permission success; Android 13 notification permission is optional; JUnit tests and Android CI pending |

PR #41 was closed because its older-base changes were re-created on current main in PR #53.

## Superseded or deliberately not merged

- **PR #43:** closed because the exact topology-view indicator file is already present on current main.
- **PR #44:** closed because the Android Gradle configuration on main is newer (0.2.3); the 0.2.1 release branch is superseded.
- **PRs #45 and #46:** their resource-resolution and resource-table documents are preserved in PR #51.
- **PR #47:** its draft specification, vector generator, and vectors are preserved in PR #51. The draft was corrected to describe current CAP_FAX behavior and to avoid presenting itself as an IETF submission.
- **PR #48:** its x64 research corpus and Python test are preserved in PR #51. The x256 envelope remains research-only and is not executed as a production feature.
- **PR #50:** not merged. Its BLE `text.message` implementation broadcasts to every connected peer and does not enforce a recipient-bound authenticated envelope. The proposal document is archived with that limitation recorded.
- **`feat/lweb13-rlink-readonly-panel-v1`:** the aggregate-only panel was ported to current pages through PR #52 using a shared module and strict public-schema validation. The branch's older page snapshots were not merged wholesale; its historical Python-reference note is archived.

## Branch findings that block blind merging

The design and audit documents for the blocked C-GPU, PSTN fax, RP13E-v2, kernel-reference, WebGPU receiver, and text-message proposals have been copied into `docs/archive/` with explicit status and compatibility warnings. Their unreviewed or incompatible implementation files have not been activated on main.

| Branch family | Finding | Disposition |
|---|---|---|
| `feat/rp13-gpu-map-tiles-v1`, `feat/webgpu-receiver-acceleration`, `archive/main-before-unification-2026-12-17` | The experimental WebGPU receiver interprets prototype mode/header fields as if they were the canonical RP13 frame. Current RFC opcodes are distinct; the receiver also lacks the canonical admission/state-authority boundary. | Do not merge as active receiver code. Reimplement against RFC0001 and the current state engine first. |
| `feat/lweb-pstn-ingress-adapter` | `lweb_fax.py` uses `@dataclass` without importing it; TIFF inspection loads image data before enforcing a safe dimension bound; the QR path accepts payload sizes beyond a single high-error-correction QR symbol's capacity. | Do not merge until import, input-size, QR-capacity, and custody-state tests are fixed. |
| `feat/lweb-cgpu-v1-standard` | Candidate CPU/WebGPU compute layer is not hardware-validated. Review found mutable task-input references across async fallback, incomplete lifecycle enforcement after destroy, and insufficient scheduler input/size validation. | Keep experimental; fix and test before activating or wiring into RP13. |
| `rp13e-v2-auth`, `archive/rp13e-auth` | Experimental envelope has a 24-bit authentication tag, AES-CTR mode is specified but not implemented, and the reference decoder does not reject every unknown inner opcode after authentication. | Not production security; do not enable or merge as the RP13 v1 transport. |
| `integration/kernel-reference-adapter-v0.1` | Its reverse-pointer adapter assumes a 0x2x/0x23 header interpretation. Current RFC0001 assigns 0x11 to TABLE_PTR and 0x23 to WEB_PATCH_EX. | Wire-format mismatch; do not merge until aligned to the current RFC. |
| `ops/ai-fix-dispatch-v0.1` | Workflow-run trigger lacks a trusted-branch/fork restriction and forwards failed logs to an external webhook. It also watches a stale workflow name. | Security review required; do not install or enable. |
| `feature/lweb-rp13-map-host`, `feature/lweb-session-mainline`, `feature/rpj-binding`, `feat/topology-is-system` | These are substantially behind main and contain older versions of core codecs, state engines, bus/server files, Android files, and workflows. | Do not merge whole branch snapshots; port only individually reviewed changes. |
| `integration/lweb-map-v1`, `phase2/rlink-reticulum`, `unify/rp13-authority` | These branches contain older snapshots of codecs, engines, bus/server files, and specifications. The latest RFC/design material needed from phase2 is preserved by PR #51; current runtime files on main are newer. | Do not merge whole branch snapshots. |
| `docs/rlink-compatibility-boundary` | Its compatibility-boundary document is older than the version already on main. | No merge required. |
| `audit/snapshot-2026-12-10*` | Frozen snapshots of main and historical PR heads; these are audit evidence, not active development branches. Their individual contents have not been re-merged. | Retain as provenance until an authorized branch-cleanup pass; do not merge snapshot branches. |
| `fix/js-state-engine-fixture-v0.1` | Main already has a vectors fixture; this branch's generator would replace it with an older schema and older test file. | Superseded; do not merge wholesale. |

## Already-contained work

Comparisons against main showed no additional commits on these branch tips at the time of review: `archive/rp13-final`, `archive/2026-12-17-lweb-map`, `archive/2026-12-17-lweb-resource-engine`, `archive/2026-12-17-unified-rp13-engine`, `feature/stateless-fax-resource-bridge`, `integration/lweb-resource-engine-v1`, `integration/unified-rp13-engine-v1`, and `lweb13-v1-open-join`. Their tips are already contained in main; they do not require another merge.

## Mainline compatibility fixes identified

**Merged in PR #42:**
- WebSocket topology handlers observe client closure and cancel sender tasks, preventing shutdown from waiting indefinitely on a queue read.
- The bus accepts an explicit UDP port and its integration tests use dynamically allocated ports rather than a hard-coded port.
- RPJ nozzle calls use keyword identity arguments compatible with the current API.

**Pending in PR #53:**
- MNP resource reverse-pointer projection avoids revision churn on no-op runs, selects the highest manifest revision independent of list order, and binds imported MNP node IDs/RIDs to the exact local content CID and manifest revision.

**Pending in PR #54:**
- Android BLE startup rechecks actual required permission state after the callback, handles empty callback results safely, and treats Android 13+ notification permission as optional.

**Pending in PR #51:**
- RFC0001 §10.1 documents the existing CAP_FAX baseline lifecycle: first CAP_FAX HELLO creates a blank baseline; repeated CAP_FAX HELLO preserves it; capability removal or peer expiry clears it. Python and JavaScript regression coverage accompanies the clarification.

## Branch cleanup limitation

The repository had **45 branches** after PR #52 merged and PR #54 opened; this includes the three temporary integration branches. The connected GitHub operations available in this session support branch search, file/commit changes, PR creation, and PR merge, but do not expose a branch/ref deletion operation. Therefore, obsolete branch refs have not been deleted or represented as deleted. After their content is safely integrated or explicitly superseded, the remaining non-main refs still require deletion through GitHub's branch-management interface or an authorized deletion integration.

## Verification boundary

CI results apply only to the exact commit and workflow run reported by GitHub. Passing software tests does not establish physical radio, acoustic, PSTN, Android-device, or GPU-hardware interoperability. No simulated hardware validation is claimed. Experimental profiles and research vectors are not production protocol support.
