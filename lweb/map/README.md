# LWeb Topology — infrastructure projection

LWeb Topology is a CPU-authoritative, headless-capable infrastructure component shared by machines and human-facing consumers. The browser page is only a projection. The topology model does not depend on Canoe, a browser, GPS, map tiles, a GPU, Wi-Fi, Ethernet, or conventional Internet.

## Online means participating in LWeb

“Offline” is not the right description for an LWeb RF network merely because it has no conventional Internet uplink. An LWeb node can be online within LWeb over RF. DTN changes delivery timing, not network existence: a participant may exchange immediately when a path is available, or queue and forward data until a path returns.

The model keeps separate:
- Membership: unknown, candidate, member, or gateway.
- Delivery mode: realtime, store-forward, intermittent, or unknown.
- Current reachability: established only by a fresh, evidence-backed round trip.
- Authorization: independent of discovery, membership, and reachability.
- Transport: RF, Wi-Fi, Ethernet, USB, UDP, WebSocket, Internet, or unknown.

A participating DTN node without a fresh round trip is participating-deferred, not automatically offline. A fresh round trip can make it reachable-now. A third-party map record remains discovered; it is never promoted to LWeb membership or online RF status by inference.

## Topology quality

The shared model records nodes, relationships, observations, provenance, freshness, and reverse adjacency. Coordinates are optional enrichment only. Health summaries report current reachability, deferred participants, verified links, recent round trips, and transport diversity. They do not fabricate reliability, capacity, or routes when evidence is absent.

A large node count is not a useful network by itself. Quality depends on verified reachability, freshness, diverse paths/transports, capacity, reliability, and provenance. Logical relationships and current temporal availability are distinct.

## Runtime boundaries

- RP13 frames are admitted/applied by UnifiedRP13Engine; the map adapter consumes semantic outcomes and does not decode or alter the 13-byte wire format.
- Resource resolution delegates to LWebResourceEngine; topology may reference resolved resource metadata but does not duplicate resource bodies or resolution logic.
- R-LINK contributes existing route/link observations; it is not replaced by a second routing protocol.
- CMOM remains the capability/instruction layer.
- MNP is not activated by this candidate. No new pointer or hydration protocol is introduced.
- Canoe may present the same topology to people. Machines consume the same records directly and do not need to open the map.
- WebGPU is optional presentation/acceleration. CPU state remains authoritative.

## Browser projection

index.html and map-view.js render an offline-capable relationship graph using local SVG. No external map library, map tile, CDN, or GPS is required to open the topology view. The optional public discovery action calls SoCal Mesh Meshview; those records are third-party discovery seeds, not LWeb infrastructure. If that source is unavailable, local topology remains intact.

Solid lines represent verified relationships, dotted lines discovered relationships, and animated lines only explicitly active flow. No flow animation is inferred from a static edge.

## Host integration and status

A trusted local host can expose LWebMapRuntime.snapshot() as window.__LWEB_MAP_BOOTSTRAP__ before loading the page. The static page cannot host Python RP13/Resource Engine processes or access a radio by itself; those remain host responsibilities.

Implemented in this candidate: conservative online/DTN semantics, transport and round-trip fields, topology health summary, offline SVG relationship projection, local snapshot import, optional external discovery, and tests for status derivation.

Not established: live RF membership, a deployed LWeb RF WAN, a real RF round trip, live R-LINK/CMOM feeds, persistence, or production authorization. These require actual local host observations and configured transports.

## Live host handoff

The browser projection exposes the same in-memory topology through window.__LWEB_TOPOLOGY__ for a trusted local host bridge. It accepts versioned host snapshots and already-admitted semantic events/bundles. This is an integration surface only; it adds no RP13 opcode, transport, identity system, or second topology database.
