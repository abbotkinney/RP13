# RP13 host → shared LWeb topology

The host adapter is `lweb_map_runtime.LWebMapRuntime`. It delegates every raw 13-byte frame to `UnifiedRP13Engine.process_frame()`. Only accepted and applied semantic outcomes become observations. An admitted `WEB_PATCH` or `WEB_PATCH_EX` is passed to `LWebResourceEngine.resolve_rp13_event()`; resource records and provider relationships are added to the same topology snapshot.

## Run the integrated host

The existing `lweb13_bus.py` remains the binary RP13 UDP ↔ WebSocket relay. Supplying the canonical anchor table enables the headless RP13 + Resource + Topology runtime and a separate, read-only topology snapshot WebSocket:

```sh
python -m pip install websockets
python lweb13_bus.py --anchors anchors.bin --serial-peer-id 7
```

- RP13 binary WebSocket: `127.0.0.1:8765` (one 13-byte binary frame per message).
- RP13 UDP relay: `127.0.0.1:9150`.
- LWeb topology snapshots: `127.0.0.1:8766` (versioned JSON host interchange, read-only).

The UDP ingress is the point where frames enter `UnifiedRP13Engine`. HELLO establishes a source-address → node-ID association for subsequent frames that do not carry a node ID. Explicit node IDs in HELLO, KEYFRAME_GPS, WEB_OPEN and WEB_PATCH_EX are taken from the decoded, admitted RP13 event. The resource engine is invoked only for accepted/applied page patches.

The host persists resources in `.lweb-resource-store` by default (SQLite manifests plus SHA-256-addressed objects). Set `--resource-store PATH` to choose another local directory. The store is local to this host; it does not replicate resources to peers. The host can load locally configured page templates, namespaces and RP13 slot bindings with `--topology-config`:

```json
{
  "templates": [
    { "template_id": 1, "slots": [1, 2], "actions": [1] }
  ],
  "namespaces": [
    { "authority": "venice", "allow_unsigned": false }
  ],
  "slot_bindings": [
    { "node_id": 7, "page_id": 1, "slot_id": 2, "name": "lweb://venice/home" }
  ]
}
```

`allow_unsigned` defaults to false. A slot binding is only a local name association; it does not create a resource, authorize a peer, or make an unsigned manifest trusted. Resource objects/manifests must already be installed in the local Resource Engine under its namespace policy. A missing local object is reported as unresolved, not fabricated.

## Map and Canoe consumers

Both human interfaces consume the same authoritative host snapshot stream; neither runs a second RP13 engine.

- LWeb map: connect to `ws://127.0.0.1:8766`. Override with `window.LWEB_TOPOLOGY_WS_URL` or the page query parameter `?host=ws://HOST:8766`.
- Canoe / Venice Connect: enter the same host endpoint in the **LWeb Machine Network** panel. It is read-only and separate from the conventional Internet Network Atlas.
- Machines may consume `LWebMapRuntime.snapshot()` directly without either UI.

For a phone or another machine, bind the topology listener to a specific trusted LAN/VPN interface using `--topology-host` and enter that host address in Canoe. The topology socket currently has no TLS or client authentication. Do not expose it to the public Internet; use a trusted LAN/VPN or a TLS-authenticated reverse proxy. When a page is served over HTTPS, browsers require `wss://`; the local prototype server itself speaks plain WebSocket.

## Serial / LoRa bridge path

The existing `live_bridge.py` now acts as a serial-to-host-bus adapter. It no longer starts a competing WebSocket server by default. With a connected RP13 LoRa USB bridge:

```sh
python -m pip install websockets pyserial
python lweb13_bus.py --anchors anchors.bin --serial-peer-id 7
python live_bridge.py --serial /dev/ttyACM0
```

Replace `7` with the single remote RP13 peer ID expected behind that serial link, and use the actual serial device path for the host. The serial reader forwards only validated 13-byte RP13 frames to the bus over a dedicated local UDP source port (default `127.0.0.1:9151`). The bus uses the configured peer ID as transport-side context for opcodes whose 13-byte payload does not carry a node ID. The serial transport is marked RF by default; override with `--serial-ingress-transport` only when appropriate.

The bridge sends no generated/demo node traffic by default. `--simulate` explicitly enables a synthetic demo node; `--camera` explicitly enables camera-derived FAX data. Those modes are not real RF observations.

**Single-peer limitation:** the transparent SX1262 bridge carries raw 13-byte frames and does not provide a per-packet sender address. A configured `--serial-peer-id` is safe only for a one-peer point-to-point link. If a single radio receiver multiplexes several peers, TABLE_PTR and FAX_DELTA do not contain sender IDs; the host rejects those no-ID frames unless a trustworthy peer context is available. Explicit-ID frames can still be admitted. Do not assign the last HELLO seen to all subsequent frames on a multi-peer channel. A source-aware radio transport adapter is required before claiming general multi-peer RF operation; this can be added outside RP13 without changing its 13-byte wire format.

The standalone bridge WebSocket, if explicitly enabled with `--serve-ws`, listens on port 8767 so it does not collide with the canonical RP13 bus on 8765.

## Snapshot contract

The host exports JSON with `schema_version: 1`, `revision`, `nodes`, `links`, and `observations`. This JSON is an internal host-to-view projection, not a new wire format. The browser validates and imports the full snapshot, replacing prior host-owned records while preserving separately imported external discovery candidates. It does not accept raw RP13 frames from third-party sources.

## Online / DTN semantics

Nodes and links distinguish membership, delivery mode, current reachability, evidence, provenance and authorization. A member using store-and-forward or intermittent delivery remains a participating-deferred member between contacts. A fresh evidence-backed round trip is required for reachable-now. Membership and reachability do not grant authorization. Missing fields remain unknown; no status is inferred from coordinates or a third-party map.

## Boundaries and deployment status

- The binary relay and topology stream are separate endpoints. RP13 remains exactly 13 bytes; no opcode or frame change.
- The topology socket is a read-only JSON projection and cannot transmit frames.
- The default listeners bind to loopback. Exposing UDP or either WebSocket on a LAN requires explicit interface binding and firewall scoping.
- The bus is still an unauthenticated plaintext prototype. This software connection does not prove RF reachability, a deployed host, production identity, authorization, or live hardware operation.
- Optional public discovery remains a separate manual action; third-party records are candidates only and never become LWeb members or transit-authorized nodes by discovery alone.
- Persistence and learned-memory storage are not implemented. The operational/encounter/learned labels are classifications only.


## Public read-only relay (optional)

Do not expose port 8766 directly to the Internet. The optional publisher `lweb/map/publish_topology.py` connects outward from the host to the authenticated Render WSS relay and copies only schema-v1 JSON snapshots. It cannot send frames to the RP13 bus. Configure `LWEB_TOPOLOGY_RELAY_TOKEN` in the host environment to match the relay's `LWEB_TOPOLOGY_HOST_TOKEN`; keep that value out of source control. The public map consumes `/viewer`, which is read-only and does not require the host token.

The relay is an optional projection transport. It does not replace `lweb13_bus.py`, `UnifiedRP13Engine`, `LWebResourceEngine`, or the topology runtime, and it does not alter RP13's 13-byte wire format. Its latest snapshot is in memory only; after a relay restart or free-tier sleep, the host publisher reconnects and republishes the current snapshot.
