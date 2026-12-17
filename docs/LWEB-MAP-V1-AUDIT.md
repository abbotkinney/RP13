# LWeb Map v1 — implementation and independent audit

**Candidate branch:** `integration/lweb-map-v1`  
**Review PR:** #17 (draft; not merged)  
**Scope:** map/topology integration only. RP13 wire contract unchanged.

## 1. Integration audit

The map is an application layer over the existing unified RP13 and Resource Engine candidates.

- `LWebMapRuntime.process_frame()` delegates admission and application to `UnifiedRP13Engine.process_frame()`; it does not decode or reinterpret raw bytes.
- Only a result marked accepted, applied, and `APPLIED` becomes an RP13 map observation.
- `refresh_from_engine()` projects peer identity and GPS keyframes into topology records, preserving nodes that have no coordinates.
- `resolve_resource()` delegates to `LWebResourceEngine.resolve_rp13_event()`; it does not implement a second resolver.
- `LWebMapEngine.importHostSnapshot()` maps the host's versioned JSON snapshot into the browser store.
- CMOM and R-LINK adapters accept explicit normalized records. No production CMOM or R-LINK endpoint is configured.
- MNP is intentionally disabled and explicitly deferred to Version 3. No hydration, identity inference, or pointer splicing is claimed as implemented.

No RP13 opcode, 13-byte frame layout, transport rule, radio permission, or RP13E security behavior is changed.

## 2. Independent implementation audit

- Node IDs are required; coordinate pairs are validated; topology records without coordinates remain valid.
- Links require two existing, distinct endpoints. Forward and reverse adjacency indexes are rebuilt from the canonical store.
- Public node positions are rounded to a 0.01-degree grid before rendering.
- Meshview node timestamps are converted from microseconds; coordinate fields are converted from E7.
- Neighbor and traceroute edges are imported only when both endpoint records are known. Their source window is retained as provenance; they are not represented as guaranteed live routes.
- Router/repeater roles and MQTT-gateway status are marked as unverified candidates only. All third-party records remain `not-authorized`.
- The browser tries direct public GETs and then a no-key CORS GET proxy. Requests omit cookies and authorization. A failed source request produces an error; no fixture or generated node is substituted.
- The CPU remains authoritative for identity, topology, freshness, evidence and policy. The GPU receives disposable scene buffers only.
- The renderer follows the shared Scene ABI v1: 32-byte node records, 32-byte directed-edge records, integrity=unknown, zeroed reserved fields, and all four declared bindings (node buffer, edge buffer, thumbnail array, sampler). It reuses the existing LWeb `LWebGPUContext`; it does not create a second resource manager.
- Leaflet is retained as the renderer fallback.

## 3. Real data source

The external source is the SoCal Mesh Meshview instance. The app requests public node records plus neighbor and traceroute edge feeds. The Meshview community describes its map as real-time data from MQTT uplinkers and explicitly notes that nodes appear only when their owners enable MQTT reporting. Therefore this is a useful public discovery seed, not a census of every radio node or every possible relay.

A public router role or MQTT gateway marker is not evidence that the operator offers open transit. The UI deliberately uses `candidate-transit-unverified` and `candidate-network-gateway-unverified`; neither grants access, control, or permission to transmit.

The CORS fallback is a third-party service used only for public GETs. It can see the public request URL and request metadata. No private data, cookies, or credentials are sent.

## 4. Verification results

- **JavaScript map tests:** 20 passed locally.
- **JavaScript syntax checks:** passed for map modules and adapters.
- **Python compile check:** passed for the host bridge and integration tests.
- **GitHub Actions:** run #521 completed successfully. The job passed Python compilation, Python unit tests, JavaScript receiver parity, LWeb Map contract tests, and browser-module syntax checks.
- **No hardware test** was run or requested.
- **No actual WebGPU device/browser rendering test** was performed; the ABI packer is tested, and runtime failure falls back to Leaflet.
- **No end-to-end browser fetch** was performed from the stateless URL. The API paths and response fields were checked against the Meshview implementation; the browser code has mocked contract tests. The live request may still be affected by upstream availability, proxy limits, or a source API change.

## 5. Version 1 review and current candidate

The first pass was a CPU-only map shell with a generic public-node feed and incomplete live topology. The current candidate improves it by:

1. Using the regional SoCal Mesh Meshview source rather than a broad global node feed.
2. Importing both neighbor and traceroute relationships.
3. Keeping unmapped nodes in the topology model.
4. Adding the host-side bridge to the actual unified RP13 and Resource Engine APIs.
5. Reusing the existing LWeb WebGPU manager and common Scene ABI v1.
6. Keeping MNP out of scope until its identity/hydration contract is ready.

This is a tested implementation candidate, not a production-certified release. The static page runs the JavaScript LWeb Map engine and public discovery adapter. It does not itself host the Python UnifiedRP13Engine/Resource Engine processes or connect to local radio hardware; a trusted local host must supply the optional `window.__LWEB_MAP_BOOTSTRAP__` snapshot.

## 6. Release boundary

Implemented: map model/store/index, scene builder, inspector, browser view, SoCal Mesh live-feed adapter, RP13/CMOM/R-LINK adapters, disabled MNP boundary, Python RP13/Resource Engine bridge, Scene ABI packer, optional WebGPU renderer, Leaflet fallback, fixtures and tests.

Not implemented: MNP hydration, persistent map database, live CMOM/R-LINK production connectors, public machine enrollment, radio transport, RF verification, Canoe host deployment, or production authorization of third-party hubs.

**Decision:** keep this as a draft candidate. Do not merge to main until the stateless browser app has been opened in a real browser and the live feed plus WebGPU/Leaflet fallback have been observed. The existing CI pass is software-contract validation, not a substitute for that final browser check.
