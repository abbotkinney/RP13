# LWeb mesh layer matrix

This document records the current integration boundaries across Canoe and RP13. It is intentionally explicit about what is connected, what is only an adapter, and what is still a design/integration task.

## Layer map

| Layer | Responsibility | Current implementation / boundary |
|---|---|---|
| Device identity | Stable machine identity, key epoch, fingerprint pinning | Canoe LWebNodeRuntime and host-provided DeviceIdentityProvider. Browser pages do not mint privileged device keys. |
| Node capabilities | Default-deny local permissions and privileged-operation confirmation | Canoe CapabilitySet and authorizePrivilegedOperation. |
| Discovery and rendezvous | Find candidate nodes and exchange signed, expiring descriptors | Reticulum/RNS announce/path discovery exists within RNS. LXMF has delivery/propagation announcements. The RPJ WebSocket gateway currently authenticates subscribers but does not publish signed peer descriptors. |
| Mesh membership and authorization | Decide which discovered nodes may participate, relay, publish, or consume | Explicit trust registries, RPJ per-node HMAC keys, LXMF source-hash-to-RP13-node binding, and existing StateEngine admission. A transport connection or sigil challenge is not authorization. |
| Sigil reachability | Establish an observable candidate path/relationship | Canoe contains an older five-bit parent/child challenge. It proves a round trip only; it is not identity or permission. Do not treat it as the final 36/72-symbol or compound-bit specification. |
| Frame and envelope | Preserve canonical protocol bytes while adding carrier metadata | RP-13 remains the 13-byte frame. RPJ v1 wraps unchanged frames, signs node/expiry/frame data, and rejects unsupported service routing. |
| Transport convergence | Move frames/resources across multiple media without changing their semantics | Canoe AdapterHub deduplicates and accounts frames across adapters. RPJ WebSocket is an IP adapter; BLE/serial/radio adapters remain distinct. |
| Reliable resource transfer | Move larger LWeb objects with manifest and content verification | lweb_reticulum_adapter.py uses RNS Link/Resource APIs and verifies publisher binding, manifest fields, size, and CID before Resource Engine publication. |
| Routed message delivery | Send asynchronous messages and store/forward when direct delivery is unavailable | lweb_lxmf_adapter.py carries signed RPJ envelopes through LXMF. LXMF handles message routing/delivery; LWeb separately validates the RPJ payload and applies the frame. |
| Application and topology | Resolve resources, update state, project topology | Existing LWeb Resource Engine, Unified RP13 Engine/StateEngine, and map runtime remain authoritative. Carriers do not create parallel registries. |

## Current end-to-end paths

### Canoe browser to RPJ stream

Canoe's host-provisioned LWebNodeRuntime initializes first. The RPJ WebSocket adapter obtains a short-lived read token from a trusted host callback, subscribes to /v1/stream, decodes unchanged frame bytes, and hands them to AdapterHub. Outbound publish is disabled unless the host supplies a signer that binds the exact frame bytes to an RPJ envelope.

This is a browser-to-server IP path. It is not yet browser-to-browser WebRTC, peer rendezvous, or RF.

### Reticulum resource transfer

The Reticulum adapter transfers LWeb resources over an authenticated RNS Link and reliable Resource API. It verifies the RNS identity against the trusted peer map, checks the resource manifest and content hash, then calls the existing Resource Engine. It does not carry a raw RP-13 frame stream.

### LXMF message delivery

The LXMF adapter carries an RPJ JSON envelope in an LXMF message. It validates the LXMF message signature, maps the LXMF delivery source hash to an RP-13 node ID, verifies the RPJ HMAC/expiry, deduplicates, and applies the canonical frames through the existing StateEngine. LXMF destination hashes, RNS identity hashes, RP-13 node IDs, and Canoe gateway IDs are separate identifier spaces.

## Not yet complete

- A production browser session/token broker and host signing integration for Canoe.
- Signed peer descriptor exchange over the RPJ WebSocket stream.
- Browser-to-browser WebRTC signaling, ICE/STUN/TURN policy, and DataChannel adapter.
- The authoritative upgraded MNP/sentinel/crawlway/group-rendezvous specification and its integration into the node lifecycle. The abandoned MNP daemon is not revived as the active design.
- The final 36/72 sigil alphabet and compound-bit mapping. The old five-bit challenge remains a reachability experiment only.
- Live two-host Reticulum and LXMF interoperability tests, including a physical RNode/LoRa interface where configured.
- Durable cross-restart idempotency, receipts, and store-and-forward policy across all carriers.

## Non-negotiable invariants

1. A transport connection does not imply mesh membership.
2. Discovery does not imply authorization.
3. A sigil/XOR relationship token is not cryptographic authentication.
4. RP-13 frame bytes remain canonical; carriers do not silently repurpose frame fields.
5. Reticulum identity hashes, LXMF delivery hashes, RP-13 node IDs, and Canoe gateway IDs are never interchangeable.
6. Every carrier hands admitted data to the existing LWeb engines rather than maintaining a competing state or resource database.
