# LWeb Map v1 — topology-first application layer

This is the first map integration candidate for the unified RP13 engine plus LWeb Resource Engine. No RP13 13-byte wire changes.

## Runtime
CPU-authoritative model/store/index own identity, links, observations, provenance, freshness and reverse relationships. RP13 adapter accepts only admitted/applied engine outcomes, never raw frames. CMOM and R-LINK adapters accept explicit bundles; no live production feeds are configured. MNP is disabled and deferred to Version 3.

## Real regional data
The first external source is SoCal Mesh Meshview: https://meshview.socalmesh.org/map. Its public API exposes `/api/nodes`, `/api/edges?type=neighbor`, and `/api/edges?type=traceroute`. The map requests a 30-day active node window and a field allowlist; nodes without coordinates remain in topology. Displayed coordinates are rounded to a 0.01-degree grid. The edge endpoint returns recent neighbor/traceroute edges from a 12-hour window; these are reported observations, not guaranteed live routes.

Router/repeater role is marked only `candidate-transit-unverified`; MQTT gateways are `candidate-network-gateway-unverified`. Neither implies open relay service or permission. Open shared hub status requires explicit operator/community publication of availability and terms.

Meshview's server configuration does not expose CORS headers. The stateless page tries direct GET then the keyless `https://proxy.cors.dev/` GET proxy. Only public GETs are sent; cookies and authorization headers are omitted. The proxy sees the public API URL and request metadata. If both paths fail, the page reports failure and never inserts sample data.

## MNP
MNP is intentionally not connected in v1. Version 3 must define identity binding, request/response hydration, cache admission, revision/freshness checks and relationship splicing before enabling it.

## GPU
`map-scene-abi.js` packs LWeb common Scene ABI v1 (32-byte node and directed-edge records) on CPU. `map-gpu-renderer.js` uses existing `abbotkinney/lweb` `LWebGPUContext`; it does not create a second device manager. GPU receives disposable presentation buffers only. Integrity stays unknown unless a CPU verifier proves it. Leaflet remains fallback.

## Host integration and limits
Python `lweb_map_runtime.py` delegates frame admission to `UnifiedRP13Engine` and resource resolution to `LWebResourceEngine`. Its snapshot can be injected as `window.__LWEB_MAP_BOOTSTRAP__` (HOST-INTEGRATION.md). The stateless page runs the map engine and public discovery adapter but cannot itself host those Python processes or connect to local radios. No CMOM/R-LINK production endpoint is configured.


## Resource Engine topology connection
The Python host bridge adds a resource node after a successful Resource Engine resolution and links it to the RP13 node/page/slot that referenced it. The map stores RID, CID, revision, media type, publisher, freshness, verification and provenance metadata; it does not copy resource bodies into the map. Failed resolutions become observations rather than fabricated resource nodes.
