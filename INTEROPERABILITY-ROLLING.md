# RP13 Rolling Interoperability Sheet

**Status:** Proposed interoperability guidance; SHOULD-level recommendations; no wire-format change  
**Family identity:** RP13  
**Scope:** RP13 base frame, RP13E profile, runtimes, adapters, and conformance evidence  
**Updated:** 2026-12-22

## 1. Stable identity

RP13 is the umbrella name for the overall system/engine. It SHOULD remain the family identity as the implementation, registry, capabilities, profiles, and documents evolve.

The current RP13 wire format and its compatibility contract are one component of the system; the 13-byte frame is not, by itself, the definition of the entire RP13 system. RP13E is a separately identified security profile. It does not rename or replace RP13.

Routine updates SHOULD NOT create letter-suffixed family names. A new family name SHOULD be reserved for a genuinely separate protocol or system.

## 2. Version dimensions

| Dimension | Example | Increment when |
|---|---|---|
| Family | RP13 | SHOULD remain stable during routine evolution |
| Base wire version | RP13 wire v1 | Base frame interpretation changes incompatibly |
| Profile | RP13E | A distinct outer/security profile is introduced |
| Profile revision | RP13E v2 | That profile's normative behavior changes |
| Feature ID/revision | anycast-action-v1 | The feature's own contract changes |
| Registry version | 1.1.0 | Registry definitions change |
| Implementation build | repository + commit SHA | Each tested code build |
| Vector fingerprint | SHA-256 or defined CRC | Any golden vector or binary fixture changes |

Registry versioning SHOULD use semantic versioning:
- PATCH: clarification or compatible correction with no wire-behavior change.
- MINOR: additive optional registry entries or capabilities.
- MAJOR: incompatible registry/schema semantics.

A registry revision is metadata. Receivers SHOULD validate the actual wire version, profile, required features, table fingerprints, and applicable security policy.

## 3. Compatibility guidance

1. Existing RP13 byte positions, lengths, opcode meanings, and established receiver behavior SHOULD be preserved unless a separately approved compatibility change says otherwise.
2. A feature SHOULD use a stable feature ID and its own revision. An existing ID SHOULD NOT be silently redefined.
3. A sender SHOULD use an optional feature only when the receiver advertises or is provisioned for it.
4. Unknown opcodes, unsupported required features, invalid lengths, incompatible table fingerprints, failed authentication, and replay failures SHOULD fail closed.
5. An unknown optional registry entry SHOULD be ignored only when the applicable contract explicitly says it is safe to ignore. Implementations SHOULD NOT guess how unknown bytes are to be interpreted.
6. The common feature/profile set SHOULD be negotiated through an already-defined RP13 mechanism. Implementations SHOULD NOT introduce a new frame or repurpose reserved bytes as an undocumented negotiation channel.
7. RP13E authentication, replay, and anti-downgrade requirements SHOULD remain inside RP13E. They SHOULD NOT silently alter base RP13 behavior.
8. A relay that does not terminate a profile SHOULD preserve the original frame bytes exactly.

The current Anycast decision remains two distinct 0x22 WEB_ACTION argument profiles:
- opaque-arg-v1 preserves all eight argument bytes.
- anycast-action-v1 places the big-endian destination in bytes 5..6 and the six-byte service argument in bytes 7..12; the local action schema selects the profile.
Anycast SHOULD NOT allocate peer/page directory entries. A relay SHOULD forward the original frame unchanged.

## 4. Registry record guidance

Each feature/profile record SHOULD contain:
- Stable ID and feature revision.
- Status: experimental, provisional, stable, or deprecated.
- First registry release containing it.
- Required base wire version, profile, and capabilities.
- Whether older nodes may safely ignore it.
- Wire impact: none, existing-field profile, or wire-incompatible.
- Shared vector files and implementation evidence links.
- Deprecation release and replacement ID, when applicable.

Implementations SHOULD NOT reuse retired IDs. A document existing is not proof that a feature is stable.

## 5. Cross-runtime interoperability matrix

A runtime SHOULD NOT be marked PASS merely because a source file or build configuration exists. A PASS SHOULD be supported by the same normative vectors, matching result codes and state mutations, a successful test run, and retained CI output for the exact commit.

| Runtime | Required role | Evidence located | Current evidence status |
|---|---|---|---|
| Python | Reference codec, receiver/admission, state engine | RP13 rp13_codec.py, rp13_receiver.py, rp13_state_engine.py, test_conformance.py, vectors.json | Sources/tests exist; no fresh run claimed here |
| Browser JavaScript | Browser codec/state behavior | RP13 rp13_state_engine.js, rp13_atoms.js, tests-js | Sources exist; full shared matrix execution not established |
| C99 host | Portable embedded core and dispatch | RP13 rp13_dispatch.c/.h, tests/, tests/run_c_conformance.py | Sources/runner exist; fresh execution not established |
| ESP32 firmware | Same RP13 behavior on embedded target | RP13 platformio.ini, esp32_portal.ino, src/portal.cpp, src/rp13_atoms.c, src/rp13_lora_link.cpp | Build artifacts exist; firmware build and physical-radio conformance not established |
| RP13E Python | Authenticated outer profile and admission | RP13E R-LINK/gateway code, tables, target document | Full RP13E receiver/runtime listed as incomplete |
| RP13E Browser JS | Same RP13E profile semantics | No complete js/ runtime in RP13E main tree | Missing |
| RP13E C99 | Same RP13E profile semantics | R-LINK C headers are transport contracts, not a complete RP13E receiver | Missing |
| RP13E ESP32 | Same RP13E profile on firmware | platformio.ini exists; planned esp32/esp32_rp13_task.c and configured src/ tree absent from RP13E main | Not build-ready / not run |

RP13 base conformance and RP13E profile conformance SHOULD be tracked separately. Vectors SHOULD be reused only where both specifications explicitly define identical behavior.

## 6. What the ESP32 RP13 task is

The planned esp32_rp13_task.c is an embedded firmware execution task, not a new protocol and not a separate RP13 variant.

Its intended job is to connect the radio/transport receive path to the same RP13 implementation used by other runtimes:
1. Receive a complete bounded frame from the radio or transport driver.
2. Pass the bytes to the shared RP13 decoder and receiver/admission logic.
3. Apply the same capability, prerequisite, lease, and state-transition rules.
4. Dispatch only admitted frames to the application or relay path.
5. Return or record the same canonical result codes used by host vectors.
6. Keep radio-driver scheduling, interrupts, queues, and airtime policy outside the protocol codec.

It belongs in interoperability because a protocol that passes on Python and desktop C but behaves differently on an ESP32 is not interoperable across actual target devices. It is a runtime target; it does not mean browsers or servers SHOULD use FreeRTOS.

**Build mismatch found:** RP13E's interoperability document names ESP32 FreeRTOS and plans esp32/esp32_rp13_task.c. Its platformio.ini selects framework=espidf and src_dir=src, but the inspected RP13E main tree has neither a src/ directory nor esp32/esp32_rp13_task.c. The firmware build is therefore not demonstrated by platformio.ini alone.

The separate RP13 repository has an Arduino-based PlatformIO configuration for Heltec V3 and XIAO ESP32-S3, plus an ESP32 portal/LoRa implementation. That Arduino target SHOULD NOT be treated as proof that the planned RP13E ESP-IDF FreeRTOS task exists or passes RP13E vectors. Each firmware implementation SHOULD document its selected framework.

## 7. Missing interoperability coverage

### Protocol and registry
- One canonical RP13 family registry with stable ownership of opcode, profile, capability, and feature allocations.
- A compatibility table mapping each implementation to accepted wire versions, profiles, feature IDs, and registry revisions.
- Normative handling for unknown optional/required features, deprecation, and minimum compatibility windows.
- A capability-advertisement rule using an already-defined frame/profile mechanism.
- Explicit separation of RP13 base semantics from RP13E security semantics.

### Binary assets and deterministic state
- Normative RPAT/RPEX/anchor layouts: field widths, byte order, record ordering, bounds, and checksum coverage.
- Deterministic bundle generation and validation in CI.
- Shared fixtures and fingerprints for each released registry/table bundle.
- Malformed, truncated, oversized, duplicate, boundary, UTF-8, and unknown-feature tests.
- Atomic-commit tests proving failed frames leave state unchanged.

### Runtime and security
- Complete RP13E receive path: authentication, key lifecycle, replay handling, counter rollover, anti-downgrade, peer binding, revocation, and constant-time tag comparison.
- One selected normative RP13E authentication profile; experimental crypto variants remain separate until ratified.
- Cross-runtime equivalence for admission order, leases, eviction tie-breaks, error codes, and resulting state.
- Explicit memory, CPU, and queue bounds for constrained firmware.

### Transport and physical interoperability
- Radio, USB, UDP, BLE, and Wi-Fi adapter tests at the frame boundary, preserving the exact 13-byte inner frame.
- Clear ownership boundaries between protocol receiver, transport adapter, and radio/MAC scheduler.
- ESP32 board/PHY pinout, radio configuration, firmware image, serial diagnostics, and physical send/receive evidence.
- Loss, duplication, reordering, congestion, sleep/wake, low-battery, and reconnect tests.
- Physical-radio interoperability SHOULD NOT be claimed on the basis of host-only tests.

### Release evidence
- One CI entry point reporting PASS, FAIL, NOT RUN, or BLOCKED per runtime/category.
- Every PASS records repository, commit SHA, toolchain, command, vector fingerprint, and retained log.
- A release manifest ties registry revision, profile revisions, binary tables, firmware image, and tested commits together.
- A compatibility/deprecation notice precedes removal or mandatory adoption of a feature.

## 8. Release readiness guidance

A release SHOULD be described as RP13 interoperable only when the applicable RP13 system and wire/profile contracts and registry snapshot are pinned; each claimed runtime consumes the same applicable vectors; result codes and state mutations match; the firmware target builds; hardware claims have device/board/PHY evidence; unsupported-feature and downgrade behavior are tested where applicable; and the release manifest records exact commits and fingerprints.

Evidence SHOULD be reported as NOT RUN rather than PASS when it is absent. A target matrix is not a test report.

## 9. Source references

- RP13: https://github.com/abbotkinney/rp13
- RP13 Python conformance: https://github.com/abbotkinney/rp13/blob/main/test_conformance.py
- RP13 vectors: https://github.com/abbotkinney/rp13/blob/main/vectors.json
- RP13 PlatformIO config: https://github.com/abbotkinney/rp13/blob/main/platformio.ini
- RP13 ESP32 portal: https://github.com/abbotkinney/rp13/blob/main/esp32_portal.ino
- RP13E interoperability target: https://github.com/abbotkinney/rp13e/blob/main/docs/INTEROPERABILITY.md
- RP13E PlatformIO config: https://github.com/abbotkinney/rp13e/blob/main/platformio.ini
- RP13E recovery gaps: https://github.com/abbotkinney/rp13e/blob/main/docs/RECOVERY-AND-IMPLEMENTATION-GAPS.md
- RP13E registry: https://github.com/abbotkinney/rp13e/blob/main/registry/rp13-registry.json
- Protocol extension guidance: https://www.rfc-editor.org/rfc/rfc6709.html and https://www.rfc-editor.org/rfc/rfc9170.html

The RFCs support explicit extension handling, backward-compatibility rules, and exercising extension mechanisms in real implementations. They do not define RP13's version scheme.
