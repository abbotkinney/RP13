# R-LINK gateway modules

This directory contains gateway-side modules and tests vendored into the RP13
system repository.

## Reticulum adapter

reticulum_native_adapter.py is the selected first Phase 2 link candidate. It
uses an existing Reticulum shared instance, requires explicit destination
allowlisting, and maintains a persistent send journal for idempotent delivery.
Install the optional dependency from requirements-reticulum.txt on the gateway
host that actually owns the Reticulum interface.

The four adapter tests inject a fake RNS runtime. They are software conformance
tests only; they do not replace the two-device physical-link acceptance test.

## Collector and gateway agent

collector.py, gateway_agent.py, and their tests are retained as modules. The
collector's upstream standalone HTTP server is not started by RP13. Its API
routes are mounted in the existing L-Web server process through
`collector_adapter.py`; every request/response passes through Nozzle v2. Configure
`RLINK_GATEWAY_NODE_IDS_JSON` to map gateway IDs to enrolled RP13 node IDs and
`RLINK_GATEWAY_TOKEN_SHA256` with their bearer-token SHA-256 digests. The mapped
node must have an existing `RPJ_KEYS_JSON` key. Optional `RLINK_DB_PATH` selects
the SQLite file. SSE is intentionally disabled until streaming bytes can be
metered. Do not use the excluded Docker Compose deployment or separate UI.

Run the vendored Python tests from the RP13 repository root:

```sh
python -m unittest discover -s rlink/gateway -p 'test_*.py' -v
```
