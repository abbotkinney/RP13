# RP13 Rolling Interoperability Sheet

**Status:** Proposed rolling compatibility contract; no wire-format change  
**Family identity:** RP13  
**Scope:** RP13 base frame, RP13E profile, runtimes, adapters, and conformance evidence  
**Updated:** 2026-12-22

## 1. Stable identity

RP13 is the permanent protocol-family name. Do not rename the family when an implementation, registry, capability, profile revision, or document changes.

The 13-byte RP13 frame remains the base wire identity. RP13E remains a separately identified authenticated outer profile; it does not rename or replace the RP13 inner frame.

Do not create letter-suffixed family names for ordinary updates. A new family name is reserved for a genuinely separate protocol, not a routine revision.

## 2. Keep version dimensions separate

| Dimension | Example | Increment when |
|---|---|---|
| Family | RP13 | Never for routine evolution |
| Base wire version | RP13 wire v1 | Base frame interpretation changes incompatibly |
| Profile | RP13E | A distinct outer/security profile is introduced |
| Profile revision | RP13E v2 | That profile's normative behavior changes |
| Feature ID/revision | anycast-action-v1 | The feature's own contract changes |
| Registry version | 1.1.0 | Registry definitions change |
| Implementation build | repository + commit SHA | Each tested code build |
| Vector fingerprint | SHA-256 or defined CRC | Any golden vector or binary fixture changes |

Use semantic versioning for the registry:
- PATCH: clarification or compatible correction with no wire-behavior change.
- MINOR: additive optional registry entries or capabilities.
- MAJOR: incompatible registry/schema semantics.

A registry revision is metadata. Receivers must still validate the actual wire version, profile, required features, table fingerprints, and security policy.

## 3. Compatibility rules

1. Preserve existing RP13 byte positions, lengths, opcode meanings, and established receiver behavior.
2. Add a feature under a stable feature ID and its own revision. Never silently redefine an existing ID.
3. A sender may use an optional feature only when the receiver advertises or is provisioned for it.
4. Unknown opcodes, unsupported required features, invalid lengths, incompatible table fingerprints, failed authentication, and replay failures fail closed.
5. Ignore an unknown optional registry entry only when the wire contract explicitly says it is safe to ignore. Never guess how unknown bytes should be interpreted.
6. Negotiate the common feature/profile set through an already-defined RP13 mechanism. Do not invent a new frame or repurpose reserved bytes as an undocumented negotiation channel.
7. Keep RP13E authentication, replay, and anti-downgrade requirements inside RP13E. They must not silently alter base RP13 v1.
8. A relay that does not terminate a profile preserves the original frame bytes exactly.

The current Anycast decision remains two distinct 0x22 WEB_ACTION argument profiles:
- opaque-arg-v1 preserves all eight argument bytes.
- anycast-action-v1 places the big-endian destination in bytes 5..6 and the six-byte service argument in bytes 7..12; the local action schema selects the profile.
Anycast must not allocate peer/page directory entries. A relay forwards the original frame unchanged.

## 4. Registry record requirements

Each feature/profile record should contain:
- Stable ID and feature revision.
- Status: experimental, provisional, stable, or deprecated.
- First registry release containing it.
- Required base wire version, profile, and capabilities.
- Whether older nodes may safely ignore it.
- Wire impact: none, existing-field profile, or wire-incompatible.
- Shared vector files and implementation evidence links.
- Deprecation release and replacement ID, when applicable.

Do not reuse retired IDs. A document existing is not proof that a feature is stable.

## 5. Cross-runtime interoperability matrix

A runtime is not PASS because a source file or build configuration exists. PASS requires the same normative vectors, matching result codes and state mutations, a successful test run, and retained CI output for the exact commit.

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

Keep RP13 base conformance and RP13E envelope conformance as separate rows. Reuse vectors only where both specifications explicitly define identical behavior.

## 6. What the ESP32 RP13 task is

The planned esp32_rp13_task.c is an embedded firmware execution task, not a new protocol and not a separate RP13 variant.

Its job is to connect the radio/transport receive path to the same RP13 implementation used by other runtimes:
1. Receive a complete bounded frame from the radio or transport driver.
2. Pass the bytes to the shared RP13 decoder and receiver/admission logic.
3. Apply the same capability, prerequisite, lease, and state-transition rules.
4. Dispatch only admitted frames to the application or relay path.
5. Return or record the same canonical result codes used by host vectors.
6. Keep radio-driver scheduling, interrupts, queues, and airtime policy outside the protocol codec.

It belongs in interoperability because a protocol that passes on Python and desktop C but behaves differently on an ESP32 is not interoperable across actual target devices. It is a runtime target; it does not mean browsers or servers must use FreeRTOS.

**Build mismatch found:** RP13E's interoperability document names ESP32 FreeRTOS and plans esp32/esp32_rp13_task.c. Its platformio.ini selects framework=espidf and src_dir=src, but the inspected RP13E main tree has neither a src/ directory nor esp32/esp32_rp13_task.c. The firmware build is therefore not demonstrated by platformio.ini alone.

The separate RP13 repository has an Arduino-based PlatformIO configuration for Heltec V3 and XIAO ESP32-S3, plus an ESP32 portal/LoRa implementation. Do not treat that Arduino target as proof that the planned RP13E ESP-IDF FreeRTOS task exists or passes RP13E vectors. Choose and document the framework for each firmware implementation.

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
- No claim of physical-radio interoperability from host-only tests.

### Release evidence
- One CI entry point reporting PASS, FAIL, NOT RUN, or BLOCKED per runtime/category.
- Every PASS records repository, commit SHA, toolchain, command, vector fingerprint, and retained log.
- A release manifest ties registry revision, profile revisions, binary tables, firmware image, and tested commits together.
- A compatibility/deprecation notice precedes removal or mandatory adoption of a feature.

## 8. Release gate

Call a release RP13 interoperable only when the base wire contract and registry snapshot are pinned; every claimed runtime consumes the same applicable vectors; result codes and state mutations match; the firmware target builds; hardware claims have device/board/PHY evidence; unsupported-feature and downgrade behavior are tested; and the release manifest records exact commits and fingerprints.

Use NOT RUN rather than PASS when evidence is absent. A target matrix is not a test report.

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
