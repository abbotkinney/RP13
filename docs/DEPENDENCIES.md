# Integrated protocol components and provenance

The RP13 repository is the L-Web system repository. These sources are vendored
into the system repository as bounded libraries/contracts, not competing
engines.

| Component | Source provenance | Integration |
|---|---|---|
| Phonecian core trust root | [Phonecian-mirror-lab](https://github.com/abbotkinney/Phonecian-mirror-lab/tree/111da205587cc2b56a098622527c8ee958c4f9ef), commit `111da205587cc2b56a098622527c8ee958c4f9ef` | Source is vendored at vendor/phonecian-core with provenance in UPSTREAM.md. Strict Ed25519 verification, low-order/all-zero key rejection, all-zero-signature regression, and bounded out-of-order inventory-page handling are compiled and tested as part of the RP13 Rust workspace. The corresponding Phonecian-bridge Phase 0 source PR is [#29](https://github.com/abbotkinney/Phonecian-bridge/pull/29); its Rust CI passed, and the PR remains unmerged. |
| MNP overlay v3 + WireGuard NAT-punch | [hark-lweb mnp-overlay-v3](https://github.com/abbotkinney/hark-lweb/tree/mnp-overlay-v3), exact source commit `ea2240888f7522fc0d9840e68044d1f4f147246d` | Vendored under `mnp/`; MNPO transports opaque 13/19-byte frames using wire v3 only; WireGuard direct NAT punching remains a separate optional link. Host tests are added to RP13 CI; upstream KVM evidence is documented in `mnp/README.md`. Neither daemon is enabled by default. |
| R-LINK subsystem | [rp13e PR #14](https://github.com/abbotkinney/rp13e/pull/14), source commit `0c2b620fb26cc205741663ffe15ee74699c610ab` | Source is vendored under rlink/ with provenance in rlink/UPSTREAM.md. The Rust policy crate is part of the root Cargo workspace; the collector and Reticulum adapter tests run in RP13 CI. Reticulum is the single selected Phase 2 physical-link candidate. |
| RP13E experimental source history | [rp13e](https://github.com/abbotkinney/rp13e/tree/37eb7a579ab82332672891b31bf88ad17e4552cc), commit `37eb7a579ab82332672891b31bf88ad17e4552cc` | Read-only source-history pin. No RP13E engine or runtime is linked into the Phase 1 server. The 42/43-byte envelope experiment remains draft/non-normative and parked. Useful code is moved into RP13 only through reviewed, tested integration. |
| Codex profile registry | [Hark-LWeb](https://github.com/abbotkinney/hark-lweb/tree/23e7ea23b120a92962b3538c2537efb5bb4cac73), commit `23e7ea23b120a92962b3538c2537efb5bb4cac73` | Files are vendored at vendor/codex-registry with provenance in UPSTREAM.md. Codex byte `0x4D` belongs exclusively to `mnp/1`; HELLO_ECHO has no assigned opcode/profile and remains held for RFC-owner review. CI checks the vendored copy. |

Changing vendored Phonecian source requires a reviewed upstream diff, an updated
provenance commit, and a green Rust/cross-language conformance suite. Changing
the Codex registry requires a reviewed source diff and the RP13 registry guard.
