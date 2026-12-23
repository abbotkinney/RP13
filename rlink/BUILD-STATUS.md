# R-LINK integration status

**Vendored source:** rp13e branch feat/rlink-stabilization-v0.2
**Exact source commit:** 0c2b620fb26cc205741663ffe15ee74699c610ab
**System owner:** RP13

## Source snapshot evidence

The upstream CI run for this exact source head (RP13E PR #14, run
48720625661) passed:
- 25 Rust core tests;
- 13 Python gateway tests (collector, gateway agent, and Reticulum adapter);
- Rust formatting/Clippy;
- R-LINK table validation and C header smoke checks.

The four Reticulum adapter tests use a fake RNS runtime. They validate adapter
behavior, not a physical radio link. The collector suite is green in this
snapshot; the earlier failing/error state is not present in this run.

## RP13 integration status

- R-LINK source, tables, C headers, Python gateway modules, and Rust policy
  crate are vendored into the RP13 repository.
- The Rust crate is a member of the root Cargo workspace and is tested by the
  same CI workflow as Phonecian.
- The Python collector, gateway-agent, and Reticulum adapter tests are added to
  RP13 CI.
- Reticulum is the single selected Phase 2 carrier candidate.
- Collector routes are mounted by `rlink/gateway/collector_adapter.py` inside the existing `lweb_server.py` process. The adapter maps gateway bearer tokens to enrolled RP13 node IDs and charges ingress/egress through Nozzle v2. SSE is deliberately disabled until chunk-level egress metering is implemented.
- The Reticulum adapter is not yet connected to two physical devices.
- A localhost integration test exercises authenticated collector ingestion, snapshot retrieval, single-process routing, and identity/shared Nozzle accounting. The RP13 CI run for the collector mount is pending.

## Acceptance still outstanding

Phase 2 is not complete until two physical devices exchange an unchanged RP13
frame over a real Reticulum/RNode link and each device resolves an lweb://
resource from the other. Loopback, fake RNS, unit tests, and successful builds
do not satisfy that gate.
