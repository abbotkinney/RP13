# LWeb Map v1 — topology-first application layer

This package is the first map integration candidate for the unified RP13 engine plus LWeb Resource Engine. It does not change RP13's 13-byte wire format.

## Runtime
The CPU-authoritative model, store and index own node identity, links, observations, provenance, freshness and reverse relationships. The RP13 adapter consumes only admitted/applied engine outcomes; it never parses raw frames. CMOM and R-LINK adapters accept explicit normalized bundles; no live production feed is configured. MNP is disabled and deferred to Version 3.

## Real regional map data
The first external source is SoCal Mesh Meshview: https://meshview.socalmesh.org/map. Its public REST API provides `/api/nodes`, `/api/edges?type=neighbor`, and `/api/edges?type=traceroute`. The node request uses a 30-day active window and a field allowlist; the map keeps nodes without coordinates in the topology model and rounds any displayed coordinates to a 0.01-degree grid. Meshview's edge API returns recent neighbor/traceroute edges from a 12-hour window; these are reported observations, not guaranteed live routes.

Router/repeater role is marked only `candidate-transit-unverified`; MQTT gateways are `candidate-network-gateway-unverified`. Neither is proof of open relay service or permission. Open shared hub status requires explicit operator/community publication of availability and terms.

Meshview's server configuration does not expose CORS headers. The stateless page tries direct GET and then the keyless `https://proxy.cors.dev/` GET proxy. Only public GETs are sent; cookies and authorization headers are omitted. The proxy sees the requested public API URL and request metadata. If both paths fail, the page reports failure and never inserts sample data.

## MNP
MNP is intentionally not connected in v1. Version 3 must define identity binding, request/response hydration, cache admission, revision/freshness checks and relationship splicing before enabling it.

## GPU
`map-scene-abi.js` packs the existing LWeb common Scene ABI v1 (32-byte node and edge records) on the CPU. `map-gpu-renderer.js` uses the existing `abbotkinney/lweb` `LWebGPUContext` resource manager; it does not create a second device manager. The GPU receives disposable presentation buffers only. Integrity stays unknown unless a CPU verifier proves it. If WebGPU or the shared runtime import is unavailable, Leaflet remains the fallback.

## Host integration and limits
The Python `lweb_map_runtime.py` delegates frame admission to the real `UnifiedRP13Engine` and resource resolution to `LWebResourceEngine`. Its snapshot can be injected as `window.__LWEB_MAP_BOOTSTRAP__` as documented in HOST-INTEGRATION.md. The stateless page runs the map engine and public regional discovery adapter but cannot itself host those Python processes or connect to local radios. No CMOM or R-LINK production endpoint is configured.
