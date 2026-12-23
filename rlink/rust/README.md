# R-LINK Rust policy crate

This crate is a member of the RP13 root Cargo workspace. It supplies
transport-independent deterministic route and link policy primitives; it is
not an RP13 frame decoder, a cryptographic trust root, or a radio driver.

Run from the RP13 repository root:

```sh
cargo test -p rlink-core --all-targets --locked
cargo clippy -p rlink-core --all-targets -- -D warnings
```

The RP13 Rust CI runs the complete workspace on every push and pull request.
