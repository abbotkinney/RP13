# L-Web GraphQL transport status

## Current implementation boundary

The L-Web Graph GraphQL module provides a `graphql-core` schema and async
resolvers bound to one host-owned `LWebGraphRuntime`. It is an in-process
executor, not a network server.

The RP13 host does not currently expose this schema through GraphQL-over-HTTP,
GraphQL-over-WebSocket, or a GraphQL-specific listener. The existing mTLS
publisher WebSocket is a separate identity-ingress protocol; it is not a
GraphQL endpoint. Do not describe the GraphQL API as remotely reachable or
plug-and-play until an authenticated network gateway is implemented and
integration-tested.

## Subscription history guarantees

Subscription replay reads the runtime's bounded in-memory event history.
History is not persisted across process restarts and is not guaranteed to be
complete. The runtime reports `historyComplete=false` and
`cursor-precedes-retained-history` when a requested cursor predates retained
events. Live subscription queues are also bounded; overflow closes the
subscription rather than silently dropping events.

A `HISTORY_COMPLETE` delivery marks the end of the retained replay snapshot,
not proof that the node possesses the complete historical record of the topic.

## Discovery identity fields

Discovery projects map topology nodes. A `nodeRef` is a topology reference,
not a libp2p peer ID or authenticated participant identity. The `peerId` and
`targetPeerId` fields remain null unless a future authenticated binding
explicitly associates those identities. The corresponding `nodeRef` and
`targetNodeRef` fields carry topology references.

## Requirements before claiming network GraphQL support

- Add an explicit HTTP GraphQL query/mutation transport.
- Add a GraphQL WebSocket subscription transport with bounded connection and
  subscription lifecycle management.
- Define authentication and authorization for every network operation; do not
  reuse the publisher mTLS ingress as an implicit GraphQL authorization policy.
- Define payload size, concurrency, timeout, and backpressure limits.
- Add real client/server integration tests over sockets, including subscription
  replay/live transition, disconnect cleanup, and unauthorized access.
- Decide whether durable event history is required. If so, implement and test
  persistent storage and retention semantics rather than implying that the
  in-memory ring buffer is durable.
