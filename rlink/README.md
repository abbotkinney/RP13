# R-LINK — RP13 link subsystem

R-LINK is the link-selection, transport-adapter, and link-observation subsystem
inside the RP13 system repository. It is not a second protocol engine, a second
RP13 decoder, or an independent L-Web server.

The boundary is strict: UnifiedRP13Engine owns RP13 frame interpretation and
state admission. R-LINK receives an admitted/authorized RP13 frame and chooses
a configured carrier, preserves the original RP13 bytes, manages link delivery,
and reports delivery/link observations. It must not mutate the 13-byte RP13 v1
core or infer cryptographic identity from a transport address.

The first Phase 2 physical-link candidate is the native Reticulum adapter in
gateway/reticulum_native_adapter.py. Other adapter code is retained as source,
but only Reticulum is selected for the first two-device hardware test. No other
transport is activated by this integration.

The collector API and tests are included as modules. Do not start the upstream
standalone collector HTTP server, Docker Compose stack, or LoRa Room UI. The
collector routes are to be mounted into the existing lweb_server.py process.
The standalone UI and copied reference repositories are intentionally excluded.
