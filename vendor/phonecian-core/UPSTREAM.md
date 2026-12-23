# Vendored Phonecian Core

Source repository: https://github.com/abbotkinney/Phonecian-mirror-lab
Source commit: 111da205587cc2b56a098622527c8ee958c4f9ef
Source path: crates/phonecian-core

The source files in this directory are copied from that exact commit. The only
packaging change is making the crate's workspace-inherited package metadata
explicit so it can be a member of the RP13 workspace. The Ed25519 strict
verification changes, low-order/all-zero-key regressions, all-zero-signature
regression, and bounded out-of-order inventory-page handling are preserved.

This vendored crate is part of the RP13 system repository. Do not independently
update it from the upstream repository: review the upstream diff, update this
provenance commit, and run the RP13 Rust and cross-language conformance suite.
License: MIT, inherited from the source workspace.
