# LWeb background resource synchronization

`lweb_resource_sync.py` compares compact inventories built directly from the existing `LWebResourceEngine.manifests` cache. It does not create a second cache or topology.

## Flow

1. Each node publishes an inventory of resource RIDs, revision history, content CIDs, sizes, publishers and schema metadata.
2. Peers compare inventories in the background.
3. Identical histories are MATCHED; missing resources are MISSING_LOCAL; longer compatible peer histories are UPDATE_CANDIDATE; older peer histories are REMOTE_STALE; divergent histories are CONFLICT.
4. The fetch planner emits bounded suggestions only. It does not download, install, execute or authorize remote content.

## Safety

- A different CID means different bytes; it does not prove which bytes are newer.
- A higher revision is an update candidate only when it extends the same known history.
- Same-revision content changes and divergent histories are conflicts.
- Every proposed fetch still requires publisher/manifest verification and authorization.
- Inventories are advisory and unsigned in this module.
- Peer transport, provider discovery and remote installation are not implemented here.

This gives LWeb cheap cache comparison first, with content transfer deferred until a policy-controlled peer fetch is available.

## Resource Manager API

The existing LWebResourceEngine now exposes:

- resource_inventory(node_id=None): snapshot the local cache.
- compare_peer_inventory(peer_inventory): return per-RID differences.
- peer_fetch_candidates(peer_inventory, max_bytes=...): return bounded fetch suggestions.

The inventory is a small metadata summary; it does not include resource bodies. Identical current revisions are MATCHED even if a peer has extra old history, while any shared revision with conflicting content or manifest metadata is CONFLICT.
