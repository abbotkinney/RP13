# Unified RP13 Engine — system integration baseline

**Status:** Phase 2 integration branch; draft for review, not a ratified release or production certification.
**System repository:** RP13.
**Branch:** phase2/rlink-reticulum.

## Architecture rule

RP13 is the single system repository and owns the UnifiedRP13Engine, base codec, deterministic state admission, and the Phase 1 L-Web server process. RP13E names the protected admission profile inside this same engine. It is not a second engine, runtime, or service authority. The historical rp13e repository is retained as experimental source history and a pinned source while useful security work is reviewed and ported.

The original RP13 v1 core remains 13 bytes. The MNP extension remains outside that core. No Phase 1 work changes RP13 v1 opcode assignments or silently changes frame length.

## What the unified engine owns

- Explicit profile dispatch; profile is not inferred from payload length.
- RP13 v1 decoding and the existing canonical StateEngine.
- Templates, dictionaries, leases, prerequisites, bounds, pointer resolution, and deterministic state snapshots.
- A fail-closed protected-profile adapter slot. Missing or failed protected admission never falls back to RP13 v1.
- Anycast WEB_ACTION admission selected by the page template's action profile, followed by dispatch to a registered service handler.
- The MNP byte's current decode/result boundary. Authoritative MNP topology admission and routing effects are not yet connected to this Phase 1 service path.

## RP13E protected-profile status

RP13E is the protected profile name inside UnifiedRP13Engine, not a separate implementation authority. The protected-profile slot remains fail-closed until its trusted session resolution, directional key lifecycle, replay persistence/window semantics, revocation, authorization, and cross-runtime vectors are complete.

No outer protected-envelope length is normative. The 42/43-byte experiment in RP13 PR #36 is draft and parked; the older 19-byte x256 experiment is non-normative and uses a 3-byte authentication tag. Neither is the Phase 1 server ingress path. Preserve the original 13-byte core and do not create another wire format while Section 12 is frozen.

## Phase 1 vertical slice

The RP13 repository now contains one server process and an end-to-end localhost test that launches the actual lweb_server.py entrypoint as a child process and verifies it remains alive. It imports and reuses UnifiedRP13Engine, LWebResourceEngine, and LWebResourceLibrary.

1. RPJ/1 receives an envelope containing a canonical 13-byte RP13 frame.
2. The existing per-node HMAC verifies ingress and binds the frame origin to the authenticated node ID.
3. UnifiedRP13Engine admits WEB_OPEN and template-authorized WEB_ACTION frames; the action sender must match the authenticated peer.
4. The template selects the Anycast action profile. The local Phase 1 test service address is 0xFF01 (not a global registry assignment); its bounded argument identifies the games resource.
5. The engine dispatches to the minimal LSI-1 service manager (one descriptor, one service, one method).
6. The handler resolves lweb://games/profile-v1.json through LWebResourceEngine and LWebResourceLibrary.
7. The response contains the resource body and a Phonecian Ed25519 resource-manifest signature.
8. Nozzle v2 meters pre-authentication shared ingress, authenticated per-node ingress/egress frame and byte budgets, and all HTTP responses. Its initial budget values are local defaults, not normative quotas, and its counters reset on process restart. Its relay accounting API charges the original sender; a physical relay path is not yet connected.

The current frame-authentication operation is RPJ/1 HMAC. It authenticates and integrity-protects the envelope but does not encrypt it. Duplicate suppression is an in-memory, TTL-bounded idempotency cache; it resets on process restart and is not durable replay protection. The resource-manifest signature is Phonecian Ed25519. These are distinct operations. This server path does not claim that a bare RP13 v1 frame is intrinsically authenticated.

## Component boundaries

- **Wire and state:** rp13_codec.py and rp13_state_engine.py own the unchanged base frame and deterministic admission semantics.
- **Unified facade:** rp13_engine.py owns profile dispatch and shared engine execution.
- **L-Web Resource Engine:** a distinct subsystem in the same RP13 system repository/process; owns canonical lweb:// names, RID/CID identity, manifests, revisions, and resource resolution.
- **Resource Library:** persistent content-addressed object storage and revision history; it is not the resolver or service dispatcher.
- **Service Manager:** minimal LSI-1 parser/dispatcher in this Phase 1 slice; service directory and general adapters remain later work.
- **Nozzle v2:** ingress/egress accounting and master off switch. Relayed-origin accounting is implemented as an API; real relay integration remains later work.
- **MNP:** the semantic/topology adapter remains distinct from transport. MNPO wire-v3 UDP source and the optional WireGuard direct NAT-punch link are vendored under mnp/. MNPO carries opaque frames and does not parse or modify RP13; it is not yet connected to UnifiedRP13Engine or the live topology map. Wire v3 only; v4 is parked. Both daemons are disabled by default.
- **R-LINK:** vendored under rlink/ and built/tested by RP13 CI. Its Rust crate owns deterministic link policy; the Reticulum adapter is the single selected Phase 2 physical-link candidate. The collector API is mounted inside the existing lweb_server.py process through Nozzle v2. The four Reticulum adapter tests use a fake RNS runtime, not physical hardware.
- **Canoe / phone launcher:** human-facing entry paths; not part of this Phase 1 server test.

## Test gates and evidence

The Phase 1 localhost integration test exercises:

- authenticated 13-byte WEB_OPEN;
- authenticated 13-byte Anycast WEB_ACTION;
- explicit LSI caller allowlist;
- resource resolution and content digest;
- Phonecian Ed25519 manifest verification;
- Nozzle ingress and egress counters;
- master off switch.

The RP13 CI workflows are expected to run the Python conformance suite, Rust/Phonecian trust-root tests, firmware build, Android build, and NixOS microVM evaluation on each commit. A green software build is not a physical-link test. The Phase 2 gate remains two physical devices exchanging unchanged RP13 frames over a real Reticulum/RNode link and resolving an lweb:// resource from each other.

## Known limitations

- A raw RP13 v1 frame remains plaintext and unauthenticated; the Phase 1 server uses RPJ/1 HMAC ingress. RPJ/1 is not encryption, and its duplicate cache is memory-only rather than durable replay protection.
- Phonecian Ed25519 resource signing is implemented; the cross-language conformance test against the vendored Rust trust-root crate passes in CI. The Rust trust-root crate rejects weak Ed25519 public keys and uses strict verification; the all-zero key/signature regression passes. Full live enrollment/session-key derivation and active revocation are not yet wired into the server.
- The RP13E protected-profile adapter is not the Phase 1 server's authentication path and is not yet production-ready.
- R-LINK source, collector routes, Rust policy crate, and software tests are integrated; the Reticulum adapter has not been connected to physical devices. The MNPO daemon is packaged and tested but its received-frame callback is not yet connected to UnifiedRP13Engine. MNP topology effects, Canoe/launcher installation, and physical hardware operation are not demonstrated by localhost tests.
- No emergency/life-safety certification or production readiness is claimed.

## Section 12 execution freeze

Section 12 remains frozen until Phase 2 passes with two physical devices exchanging frames over one real link. No new [DECISION] entries or wire/protocol expansions before that gate. Parked work includes capability borrowing, lweb://map, password pages, and scan-first.

