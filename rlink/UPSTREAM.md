# R-LINK source provenance

Source repository: https://github.com/abbotkinney/rp13e
Source branch: feat/rlink-stabilization-v0.2
Exact source commit: 0c2b620fb26cc205741663ffe15ee74699c610ab
Source PR: https://github.com/abbotkinney/rp13e/pull/14

The R-LINK code, Rust crate, C headers, tables, API schema, collector, gateway
agent, Reticulum adapter, and tests in this directory are copied from that exact
source snapshot.

Integration documentation and the Rust crate description are edited to make
the RP13 ownership boundary explicit. The R-LINK policy and adapter source is
otherwise preserved for review and conformance.

Intentionally excluded from this system integration:
- rlink/reference/: copied snapshots of other repositories; they remain owned
  by their source projects and are not vendored as nested islands.
- rlink/ui/index.html: the standalone LoRa Room dashboard; Phase 3 has one
  chosen human entry path and one server-backed control panel.
- rlink/gateway/Dockerfile and docker-compose.yml: they launch a separate
  collector service, which is not the L-Web server process.

Do not update this vendored source by copying a sibling branch wholesale.
Review the upstream diff, update this exact provenance pin, and run the RP13
Rust, Python, table, and C-header conformance gates.
