# LWeb Map v1 — topology-first application layer

This package is the first map integration candidate for the unified RP13 engine plus LWeb Resource Engine. It does not change RP13's 13-byte wire format.

## Runtime
The CPU-authoritative model, store, and index own node identity, links, observations, provenance, freshness and reverse relationships. The RP13 adapter consumes only admitted/applied engine results; it never parses raw frames. CMOM and R-LINK adapters accept explicit normalized bundles; no live production feed is configured. MNP is disabled and deferred to Version 3.

## Real external data
The default source is `https://meshtastic.liamcottle.net/api/v1/nodes`, an API endpoint documented by the public Meshtastic map maintainer. The adapter expects a public node list and filters it to Southern California. Displayed coordinates are rounded to a 0.01-degree grid. The API response schema and browser CORS behavior were not live-verified in this build environment; if the request is blocked or the response shape differs, the page reports failure and does not substitute sample data. Regional community source: https://meshview.socalmesh.org/map.

Router/repeater role is marked only `candidate-transit-unverified`. This is not an open relay claim. Open shared hub status requires explicit operator/community publication of availability and terms. Third-party discovery never grants permission or control.

## GPU
`map-scene-abi.js` packs the existing LWeb common Scene ABI v1 (32-byte node and edge records) on the CPU. `map-gpu-renderer.js` uses the existing `abbotkinney/lweb` `LWebGPUContext` resource manager; it does not create a second device manager. The GPU receives disposable presentation buffers only. Integrity stays unknown unless a CPU verifier proves it. If WebGPU or the shared runtime import is unavailable, Leaflet remains the fallback.

## Host integration and limits
The Python `lweb_map_runtime.py` delegates frame admission to the real `UnifiedRP13Engine` and resource resolution to `LWebResourceEngine`. Its snapshot can be injected as `window.__LWEB_MAP_BOOTSTRAP__` as documented in HOST-INTEGRATION.md. The stateless page runs the map engine and public-feed adapter but cannot itself host those Python processes or connect to local radios. No CMOM or R-LINK production endpoint is configured.
