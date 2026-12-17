# RP13 host → LWeb topology contract

The Python host adapter is lweb_map_runtime.LWebMapRuntime. It delegates every raw frame to UnifiedRP13Engine.process_frame(). Only accepted, applied outcomes become RP13 observations. Resource resolution delegates to LWebResourceEngine.resolve_rp13_event().

The host exports runtime.snapshot() as JSON with schema_version: 1, nodes, links, and observations. A trusted local host may expose that snapshot before loading map-view.js:

```html
<script>window.__LWEB_MAP_BOOTSTRAP__ = /* JSON snapshot from local host */;</script>
<script type="module" src="./map-view.js"></script>
```

The browser imports the snapshot into the same topology model used by other consumers. It does not accept raw RP13 frames from third-party sources. Machines use the headless model directly and do not need the browser or Canoe.

## Online / DTN semantics

Optional host snapshot fields (seconds unless named otherwise):
- Nodes: membership (unknown/candidate/member/gateway), delivery_mode (unknown/realtime/store-forward/intermittent), transports, last_round_trip_ms, round_trip_ms, capacity, reliability, and provenance.
- Links: state (discovered/contacted/verified/reachable-now/deferred/unreachable), transport, delivery_mode, last_round_trip_ms, round_trip_ms, capacity, reliability, and provenance.

A current round trip establishes reachability only for its freshness window. A member using store-and-forward or intermittent delivery remains a participating-deferred member between contacts; it is not mislabeled offline. Membership and reachability do not grant authorization. Missing fields remain unknown; no status is inferred from coordinates or third-party map presence.

## Limits

The stateless page can render and inspect topology without conventional Internet access, but it cannot host Python processes or access a local radio by itself. A trusted local host must supply observations and transport events. Optional public discovery is a manual, separate action and never becomes LWeb membership or transit authorization.

R-LINK boundary: the adapter maps only an explicit `lweb_membership` field into LWeb membership. A generic membership claim from another radio mesh is not LWeb membership. Round-trip timestamps without explicit LWeb membership do not make a node reachable-now. This prevents an external node report from being mistaken for participation in the LWeb RF network.


## Same-page live handoff

After map-view.js loads, it exposes window.__LWEB_TOPOLOGY__ with snapshot(), health(), importHostSnapshot(snapshot), importRP13Event(result, options), importRLink(snapshot), and importBundle(bundle, options). A trusted local host that already has a permitted browser bridge can call importHostSnapshot with a newer versioned snapshot or push admitted semantic events/bundles. These are in-process JavaScript integration methods, not a new wire protocol or a replacement for the existing host transport. Updates are upserted into the shared model; stale/unreachable state must be supplied explicitly by the authoritative source rather than inferred from disappearance.
