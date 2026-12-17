# LWeb Map v1
Topology-first map package for the unified RP13 engine and LWeb Resource Engine. No RP13 wire changes.

The CPU-authoritative map model stores nodes, links and observations with provenance, evidence, freshness, memory class and authorization state. The index maintains forward/reverse adjacency and source relationships. The scene builder creates renderer-neutral scene data. The RP13 adapter accepts only already-admitted/applied engine outcomes; it never parses raw frames. CMOM and R-LINK adapters accept explicit normalized bundles; no live service endpoint is configured. MNP remains disabled and is deferred to Version 3.

Live source: https://meshtastic.liamcottle.net/api/v1/nodes, an API endpoint documented by the public Meshtastic map maintainer. Records are filtered to Southern California and displayed at a rounded 0.01-degree coordinate grid. Only owner-opted-in MQTT position reports appear. Public discovery is not proof of reachability, transit availability, identity, ownership or authorization. Regional community source: https://meshview.socalmesh.org/map.

The browser view uses Leaflet and OpenStreetMap tiles. Existing LWeb WebGPU Scene ABI may be connected later as optional rendering acceleration; GPU is not required.

Run via HTTPS or localhost. The page fetches live data at startup; no sample nodes are bundled. Tests: node --test lweb/map/tests/*.test.js.

Scope limit: this static browser app runs the LWeb Map engine and live public-feed adapter. It does not host the Python UnifiedRP13Engine or Resource Engine backend and does not connect to local radio hardware. A stateless link cannot execute a Python service; a live RP13 transport integration requires a running host-side endpoint.