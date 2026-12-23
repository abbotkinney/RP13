# R-LINK integration boundary and Phase 2 link choice

## Ownership

RP13 remains the single system repository. UnifiedRP13Engine owns frame
interpretation and deterministic state admission. R-LINK is the link subsystem:
it selects a transport, preserves the original RP13 bytes, manages delivery,
and reports link observations. It is not another RP13 engine.

## First physical link

Reticulum is the one selected Phase 2 carrier candidate. The implementation is
gateway/reticulum_native_adapter.py. It requires the Reticulum (RNS) package,
a configured Reticulum shared instance, and an allowlist of destination hashes.
The optional dependency is listed in gateway/requirements-reticulum.txt and is
not installed by the default RP13 Python test job.

The adapter tests use a fake RNS runtime. They do not prove that two physical
devices can exchange frames. The hardware gate requires two independent
Reticulum nodes with real interfaces (for example, RNode-compatible hardware),
an unchanged 13-byte RP13 frame crossing the link, and a successful lweb://
resource resolution in both directions.

## Single-process server rule

The collector API is mounted by `gateway/collector_adapter.py` inside the
existing `lweb_server.py` process. Its standalone ThreadingHTTPServer, Docker
Compose deployment, and UI are not used. The mount routes collector responses
through the same Nozzle v2 egress writer. SSE is closed (501) until streamed
chunks can be metered. No second central server process or dashboard is created.

Gateway enrollment is explicit. `RLINK_GATEWAY_NODE_IDS_JSON` maps each
collector gateway ID to an already enrolled RP13 node ID, and
`RLINK_GATEWAY_TOKEN_SHA256` contains the SHA-256 digest of that gateway's
bearer token. Every mapped node must already have a key in `RPJ_KEYS_JSON`.
The optional `RLINK_DB_PATH` selects the collector SQLite database; by default
it is stored under the L-Web resource root.

The node-side gateway agent and the Reticulum interface process may remain
separate host-side components where the physical interface requires them. They
must report into the one L-Web server and must not become competing protocol
engines.

## Inactive adapters

No BLE, Meshtastic, MeshCore, KISS/AX.25, CHIRP, or other carrier is selected
for the first physical test. Their source is not activated by this integration.
No transport or wire-format decision is added before the Phase 2 hardware gate.
