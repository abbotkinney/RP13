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
- MNP v1 is available as a first-class semantic adapter into the same topology model; it does not alter RP13 framing or grant authorization. See MNP-ADAPTER.md for its contract and limits.
- Canoe may present the same topology to people. Machines consume the same records directly and do not need to open the map.
- WebGPU is optional presentation/acceleration. CPU state remains authoritative.

## Browser projection

index.html and map-view.js render an offline-capable relationship graph using local SVG. No external map library, map tile, CDN, or GPS is required to open the topology view. The optional public discovery action calls SoCal Mesh Meshview; those records are third-party discovery seeds, not LWeb infrastructure. If that source is unavailable, local topology remains intact.

Solid lines represent verified relationships, dotted lines discovered relationships, and animated lines only explicitly active flow. No flow animation is inferred from a static edge.

## Host integration and status

The integrated host runs through the existing lweb13_bus.py relay. With --anchors enabled, UDP ingress is admitted by UnifiedRP13Engine, applied events update LWebMapRuntime, and accepted page patches are passed to LWebResourceEngine. The host publishes a separate read-only JSON snapshot WebSocket on port 8766. The map connects to that feed; Canoe's Venice Connect panel consumes the same schema. live_bridge.py now forwards validated USB-serial receive frames into that same UDP ingress and no longer competes for the canonical WebSocket port. The static page still cannot host Python processes or access a radio by itself; those remain host responsibilities. See HOST-INTEGRATION.md for exact setup and network boundaries.

Implemented in this candidate: conservative online/DTN semantics, transport and round-trip fields, topology health summary, offline SVG relationship projection, authoritative host snapshot import/replacement, optional external discovery, and the RP13 → Resource Engine → Topology host feed. Canoe PR #7 adds a read-only consumer of the same host feed.

Not established: a deployed LWeb RF WAN, a real RF round trip, multi-peer attribution behind one transparent raw serial radio bridge, automatic live R-LINK/CMOM source pollers, persistence, or production authorization. The 13-byte TABLE_PTR and FAX_DELTA frames do not carry a node ID; a single-peer serial link may use an explicitly configured peer ID, but a multiplexed radio gateway needs trustworthy transport-side peer context. The Python runtime exposes in-process import_rlink() and import_cmom() adapters, but no remote source poller is configured.

## Live host handoff

The browser projection exposes the same in-page topology through window.__LWEB_TOPOLOGY__ for same-page consumers. The live host feed is a separate WebSocket endpoint, and its JSON is internal host-to-view interchange only. Neither interface adds an RP13 opcode, changes the binary wire, creates an identity system, or introduces a second topology database.


## Geographic and satellite imagery layers

The browser projection now has a separate geographic view with a small dependency-free Web Mercator tile renderer. It is not a replacement for the topology graph or for RP13 coordinates.

Available layers:
- **USGS high-resolution imagery:** The National Map USGSImageryOnly tile cache. This is primarily US aerial orthoimagery/NAIP over the continental United States, with source resolution varying by location; it is not necessarily satellite photography or live imagery. The service metadata describes 6-inch to 1-meter imagery. USGS map services/data are public domain; the requested agency acknowledgment is shown in the map attribution.
- **NASA VIIRS satellite true color:** Global daily corrected-reflectance satellite imagery from NASA GIBS. This is a regional/global overview product at coarser resolution (maximum zoom level 9), not a street-level layer. It uses the public GIBS WMTS/XYZ pattern.
- **USGS topographic:** A geographic reference layer for terrain and place context.

The map opens centered on the configured Southern California anchor region. Drag to pan and use wheel/zoom controls. Coordinate-bearing LWeb node records are overlaid from the authoritative topology snapshot; nodes without coordinates are not guessed or placed. Tile imagery is optional external context and never becomes network evidence, node identity, coverage, or reachability.

Imagery requests require Internet access. The topology graph, local host feed, and protocol runtime remain independent of the tile providers. The browser map does not cache tiles for offline use yet. For an offline field deployment, imagery must be packaged as an explicitly sourced local tile archive; RP13/RP13E wire data remains unchanged.


## West Los Angeles amateur-radio directory

`radio-directory.js` provides an explicit, user-invoked directory layer sourced from official club pages, the ARRL club directory, and APRS-IS for:
- RadioNet LA, its published Monday wellness net, and its published N6GLA repeater use.
- The N6GLA 447.320 MHz FM repeater listing at the West LA VA campus.
- Westside Amateur Radio Club and its published club-net and monthly-breakfast information.

Use the **Load LA amateur-radio communities** control in `lweb/map/index.html`. These are declared public-directory records, not live receiver telemetry, LWeb members, verified RF paths, relay offers, or authorization. The N6GLA marker uses the published repeater-site coordinate. KF6YQV-10 is plotted from its APRS-IS position record as a stale 433.775 MHz LoRa APRS candidate (last position 2026-10-24; last direct-heard record 2026-06-09), not as a live or currently reachable gateway. The club and meeting-location records remain unmapped where a verified coordinate was not available. Source URLs and radio details remain attached to each record.

The directory is separate from the SoCal Mesh live discovery adapter. It does not open a radio, scan a band, transmit, or require an SDR.


## Public read-only topology relay

The hosted map connects by default to `wss://lweb-topology-relay.onrender.com/viewer`. The relay does not run RP13 and does not accept radio frames or commands. It forwards only schema-v1 snapshots produced by the canonical host.

Run the local RP13 host as described above, keeping its topology socket bound to loopback. In a second process, install the existing `websockets` dependency and run:

```sh
export LWEB_TOPOLOGY_RELAY_TOKEN="the-host-token-configured-in-Render"
python lweb/map/publish_topology.py
```

The publisher opens an outbound authenticated WSS connection to the relay and reads the local `127.0.0.1:8766` snapshot stream. It reconnects with backoff. The host token is not stored in this repository. The browser viewer is public and read-only; it has no host credential and cannot publish or command the RP13 host.

For a private/local viewer, `?host=ws://127.0.0.1:8766` selects the local feed. To override the public relay endpoint, use `?relay=wss://your-relay.example/viewer`.

The host publisher sends an authenticated heartbeat every 60 seconds while connected, so an active host connection keeps the free Render Web Service awake. This uses the workspace free instance-hour allowance while active (750 hours/month shared across free web services). If the host publisher is stopped, Render may spin down the relay after 15 minutes; the browser retries after a cold start and the publisher republishes a fresh snapshot. The relay keeps only the latest in-memory snapshot. No durable history is claimed.


## Unified BlueBox capability adapters

The RP13 host runtime accepts optional transport context on the existing
`LWebMapRuntime.process_frame` entry point:

```python
runtime.process_frame(
    frame,
    now_ms=monotonic_ms,
    transport="lora",
    endpoint=transport_peer_key,
    via=local_or_relay_node_id,
)
```

When transport context is supplied, the existing UnifiedRP13Engine remains the
only frame admission engine. ScoutIngress binds a transport endpoint to a HELLO
node ID for demultiplexing; because RP13 v1 is unauthenticated, that binding is
not cryptographic identity. ExchangeEvidence projects accepted receive events
into this same topology as directed, discovered links. A heard frame is not a
round trip, a delivery receipt, membership, or relay authorization.

The optional `lweb.bluebox_adapters` module also provides RouteNode delivery
discovery/retry/report state, BLE fax carousel assembly, baseline-confirmed
fax/anchor planning, burst-aligned audio FSK, and a full-SHA-256 local content
store. These are reusable software adapters, not a claim that the hardware
transport drivers are physically connected or RF-tested. See
`docs/UNIFIED-RP13-BLUEBOX-CONSOLIDATION.md` for exact boundaries and tests.


Codex v1 is available under `codex/`. Its Python and JavaScript codecs share
the canonical profile table and vectors. The dispatcher sends RP13 v1 frames
through the existing LWebMapRuntime, routes RP13E only to the explicit protected
profile adapter slot, and imports MNP JSON bundles through the semantic MNP
adapter. The moved BlueBox Bell service also uses the same runtime and WEB frame
admission; its six-character sigil is only a lookup hint, with SHA-256 used for
content-integrity checking.
