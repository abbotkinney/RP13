# LWeb Topology — implementation and independent audit

**Candidate:** integration/lweb-map-v1  
**Review:** PR #17 (draft; not merged)  
**Latest candidate head at this audit:** 43bf0afaa1a82c398960f9d9a3c506403db324d1  
**Wire contract:** RP13 v1 remains exactly 13 bytes; no opcode or wire changes.

## Architecture

LWeb Topology is the shared infrastructure data model. It is not a website, a geographic map, or a Canoe dependency. The model is CPU-authoritative and can be consumed headlessly by machines. The browser page is one human-facing projection.

- UnifiedRP13Engine owns RP13 frame admission and semantic state.
- LWebResourceEngine owns resource resolution.
- LWebMapRuntime delegates to those engines and exports a versioned snapshot.
- The topology model owns its projection of nodes, relationships, observations, provenance and reverse adjacency; it does not duplicate frame decoding or resource resolution.
- R-LINK and CMOM remain external source domains/adapters.
- MNP hydration remains disabled in this candidate; no substitute pointer protocol is added.
- Canoe can display the same shared topology, but machine operation does not require Canoe. The browser projection exposes the same-page host handoff as `window.__LWEB_TOPOLOGY__`.
- WebGPU remains optional presentation/acceleration; CPU data is authoritative.

## RF-online and DTN semantics

The model now distinguishes membership, delivery mode, current reachability and authorization. A member using store-and-forward or intermittent delivery remains participating-deferred between contacts. It is not described as offline merely because no immediate path exists. A fresh round trip with measured latency is required to classify a node as reachable-now. Third-party discovery records remain discovered and not-authorized. The R-LINK adapter maps only explicit `lweb_membership`; membership in an unrelated radio mesh is not treated as LWeb membership.

Transport metadata supports RF, Wi-Fi, Ethernet, USB, UDP, WebSocket and Internet. These are paths into one LWeb topology, not separate protocol stacks. No transport status is inferred from geography or a node count.

## Browser projection

The browser page now renders a local SVG relationship graph. It does not load Leaflet, map tiles, CDN libraries, or geographic data. It can open without conventional Internet access. Public SoCal Mesh discovery is an explicit optional action; those records are third-party candidates, not LWeb membership or open transit. If public discovery fails, local topology is preserved.

The projection distinguishes discovered relationships, verified relationships, explicitly active flow, reachable-now nodes and participating-deferred DTN nodes. No flow is animated merely because an edge exists.

## Software verification

- The preceding candidate head 70615a2aa1ec030e2a3587da895bb419525ff25b passed GitHub Actions run #549, including the LWeb Map contract tests and embedded browser-module syntax step.
- New tests cover DTN participation without a fresh round trip, current reachability from a recent round trip, stale round-trip behavior, conservative treatment of third-party observations, and topology health counts.
- Candidate head 13aa3950f847587744fe03c0a1963b514431607c has new GitHub Actions runs queued/in progress at the time of this update. Its final result must be checked before calling the latest UI/documentation changes CI-verified.
- No RF hardware, live LWeb round trip, deployed local host, real RF WAN, or production browser/radio integration has been tested.
- The three memory labels (operational, encounter, learned) are record classifications in this candidate, not a persistent learned-memory database. Topology persistence is not implemented.
- The current host bridge is a software adapter. A static browser page cannot host the Python engines or access a radio by itself.

## Important limitations

No actual LWeb-owned RF nodes are fabricated to make the graph look populated. Current external mesh records do not establish LWeb membership, reachable paths, relay permission, or resource service. Persistence and production R-LINK/CMOM connectors are not implemented. The candidate does not yet prove the complete machine behavior described by the architecture; it provides the data model, semantic gates, host bridge and projection surface for integration.

**Decision:** retain PR #17 as a draft. Do not merge to main until the latest CI passes and the local host/transport integration has been verified.