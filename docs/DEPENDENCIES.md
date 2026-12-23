# Pinned external protocol components

The RP13 repository is the L-Web system repository. These external sources are
pinned contracts/libraries, not competing engines:

| Component | Pinned source | Purpose |
|---|---|---|
| Phonecian core trust root | [Phonecian-mirror-lab](https://github.com/abbotkinney/Phonecian-mirror-lab/tree/3013e264767781bddd102864a50cc42febc085ee), commit `3013e264767781bddd102864a50cc42febc085ee` | Strict Ed25519 verification and authenticated inventory-page reordering. The Rust conformance crate consumes this exact commit. |
| Codex profile registry | [Hark-LWeb](https://github.com/abbotkinney/hark-lweb/tree/23e7ea23b120a92962b3538c2537efb5bb4cac73), commit `23e7ea23b120a92962b3538c2537efb5bb4cac73` | Profile table. Codex byte `0x4D` belongs exclusively to `mnp/1`; HELLO_ECHO has no assigned opcode/profile and remains held for RFC-owner review. |

The Rust dependency is pinned in the root `Cargo.toml`. CI checks both pinned
sources on every push and pull request. Changing either pin requires a reviewed
code/test update in this repository.
