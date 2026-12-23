# Integrated protocol components and provenance

The RP13 repository is the L-Web system repository. These sources are either
vendored into the system repository or pinned as a read-only protocol registry;
they are not competing engines.

| Component | Source | Integration |
|---|---|---|
| Phonecian core trust root | [Phonecian-mirror-lab](https://github.com/abbotkinney/Phonecian-mirror-lab/tree/111da205587cc2b56a098622527c8ee958c4f9ef), commit `111da205587cc2b56a098622527c8ee958c4f9ef` | Source is vendored at vendor/phonecian-core with provenance in UPSTREAM.md. Strict Ed25519 verification, low-order/all-zero key rejection, all-zero-signature regression, and bounded out-of-order inventory-page handling are compiled and tested as part of the RP13 Rust workspace. |
| Codex profile registry | [Hark-LWeb](https://github.com/abbotkinney/hark-lweb/tree/23e7ea23b120a92962b3538c2537efb5bb4cac73), commit `23e7ea23b120a92962b3538c2537efb5bb4cac73` | Files are vendored at vendor/codex-registry with provenance in UPSTREAM.md. The read-only profile table assigns byte `0x4D` exclusively to `mnp/1`; HELLO_ECHO has no assigned opcode/profile and remains held for RFC-owner review. Codex byte `0x4D` belongs exclusively to `mnp/1`; HELLO_ECHO has no assigned opcode/profile and remains held for RFC-owner review. CI checks this exact source revision. |

Changing vendored Phonecian source requires a reviewed upstream diff, an updated
provenance commit, and a green Rust/cross-language conformance suite. Changing
the Codex pin requires a reviewed registry change and corresponding tests.
