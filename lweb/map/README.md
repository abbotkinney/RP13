# LWeb Map v1 — topology-first application layer

This package is the first map integration candidate for the unified RP13 engine plus LWeb Resource Engine. It does not change RP13's 13-byte wire format.

## Runtime responsibilities
- `map-model.js`: canonical normalized node/link/observation records with provenance, evidence, memory class and explicit authority/availability labels.
- `map-store.js`: in-memory CPU-authoritative records and change notifications.
- `map-index.js`: forward/reverse adjacency, source and observation indexes.
- `map-scene-builder.js`: renderer-neutral scene projection.
- `map-view.js` / `map-inspector.js`: browser map and provenance inspector.
- RP13 adapter consumes only already-admitted/applied engine outcomes; no raw frame parsing.
- CMOM and R-LINK adapters accept explicit normalized bundles; no live service endpoint is configured.
- MNP adapter is disabled and deferred to Version 3.

## Real external data and limits
The default source is `https://meshtastic.liamcottle.net/api/v1/nodes`, an API endpoint documented by the public Meshtastic map maintainer. The adapter expects the public node list and filters it to Southern California. Displayed coordinates are rounded to a 0.01-degree grid (roughly kilometer scale). The API response schema and browser CORS behavior were not live-verified in this build environment; if the request is blocked or the response shape differs, the page reports the source failure and does not substitute sample data.

The SoCal Mesh community map is also linked: https://meshview.socalmesh.org/map. Its community documentation says only nodes with owner-enabled MQTT reporting appear; unlisted nodes may still exist. No undocumented private endpoints are scraped.

A router/repeater role is marked only as `candidate-transit-unverified`. It is not an open relay claim. An open shared hub requires explicit operator/community publication of availability and terms. Third-party discovery never grants permission or control.

## MNP
MNP is intentionally not connected in v1. Version 3 must define identity binding, request/response hydration, cache admission, revision/freshness checks and relationship splicing before enabling it.

## GPU
The CPU owns record validation, identity, provenance, timestamps and indexes. `map-scene-abi.js` packs the existing LWeb common Scene ABI v1 (32-byte node and edge records) on the CPU. `map-gpu-renderer.js` uses the existing `abbotkinney/lweb` `LWebGPUContext` resource manager; it does not create a second device manager. The GPU receives disposable presentation buffers only. Integrity stays unknown unless a CPU verifier proves it. If WebGPU or the shared runtime import is unavailable, Leaflet remains the fallback.

## Run and status
Serve this folder over HTTPS or localhost and open `index.html`. It fetches public node data at startup. No synthetic nodes are bundled; fixtures are empty. Tests: `node --test lweb/map/tests/*.test.js`.

The browser app runs the LWeb Map engine and public-feed adapter. The host-side `lweb_map_runtime.py` delegates frame admission to the real `UnifiedRP13Engine` and resource resolution to `LWebResourceEngine`; its snapshot can be injected as `window.__LWEB_MAP_BOOTSTRAP__` as documented in HOST-INTEGRATION.md. The static stateless page cannot itself host those Python processes or connect to local radio hardware. No CMOM or R-LINK production endpoint is configured yet.
