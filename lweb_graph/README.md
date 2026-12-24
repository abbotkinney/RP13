# LWeb Graph API

**Status:** The in-process Graph runtime, executable GraphQL schema/resolvers, publisher identity verification, authenticated publisher ingress, and optional libp2p GossipSub transport are implemented in the RP13 host code. GraphQL network serving is an embedding-gateway responsibility and is not claimed as part of this runtime.

LWeb Graph is the peer messaging and topic-propagation layer. GossipSub is an internal transport mechanism owned by the existing RP13 host; it is not a separate daemon or a replacement wire protocol.

## Layer boundaries

- **Unified RP13 engine:** canonical RP13 frame processing and wire execution.
- **LWeb Graph:** topic messaging, propagation, bounded event retention, subscriptions, duplicate suppression, and graph-level peer capabilities.
- **Topology map:** directional reachability observations and route knowledge. A map node reference is not automatically a libp2p peer ID or participant PID.
- **LWeb Resource Engine:** canonical resource identity, descriptors, revisions, dependencies, and resolution. Graph does not create a second resource catalog.
- **GraphQL API:** application-facing schema/resolvers over the in-process Graph runtime.
- **GraphQL Mesh:** optional federation/composition for capable gateways and application hosts; not required on constrained LoRa nodes.

MQTT remains an available integration path. No new RP13 opcode or frame field is introduced by this API.

## Operations

- `graphQuery`: query retained events for a topic, with an opaque continuation cursor and explicit history-completeness reporting.
- `openSubscription`: open a live subscription, optionally replaying retained history.
- `graphEvents`: consume ordered history deliveries, a history boundary, then live deliveries.
- `closeSubscription`: close a server-side subscription.
- `publish`: GraphQL mutation is intentionally disabled without a connection-bound authenticated publisher session. Use the authenticated publisher ingress.
- `discover` and `topology`: read graph peer information and the existing topology projection. Topology observations are not promoted into authenticated peer identities.

There is no public message ID. Duplicate suppression is internal and uses a bounded digest cache. Its current canonical event representation is an implementation detail, not a frozen cross-implementation wire contract.

## Subscription history and delivery

A subscription is registered and its retained-history snapshot is taken under the same runtime lock used when new events are committed. This closes the gap between "read history" and "start listening": events committed after the snapshot are queued for live delivery.

Set `SubscriptionInput.history` to `AVAILABLE` to request replay. The optional `after` cursor on `openSubscription` resumes strictly after that topic-scoped cursor. The default `NONE` starts with live events only; an `after` cursor without `AVAILABLE` is rejected. The `after` argument on the `graphEvents` subscription can also select/restart the replay cursor; it atomically replaces any pending replay snapshot before streaming begins.

Delivery order for an `AVAILABLE` subscription is:

1. `HISTORY` for each matching retained event after the supplied cursor.
2. One `HISTORY_COMPLETE` boundary carrying the snapshot cursor.
3. `LIVE` for events committed after the subscription snapshot.

A `HISTORY_COMPLETE` delivery with detail `partial:cursor-precedes-retained-history` means the requested cursor predates the oldest retained event. The retained segment is delivered, but the missing earlier history is not fabricated. An empty retained history is reported as complete only when no earlier sequence has been evicted.

History is bounded by the runtime's configured per-topic `history_limit` (default 10,000 events). Subscription queues are bounded (default 256 live events). If a live queue overflows, the runtime closes that subscription with an explicit overflow detail instead of silently dropping an event; clients should resume using the last cursor they received or issue a new history query. Subscriptions also have a bounded lease.

Cursors are opaque, topic-scoped continuation positions, not event identifiers. Clients must not parse them. The `initialCursor` returned by `openSubscription` marks the end of its initial history snapshot. If the `graphEvents(after:)` argument is supplied, it replaces that pending snapshot when stream consumption begins; the resulting `HISTORY_COMPLETE` cursor is then authoritative. Per-delivery cursors mark individual delivered events.

## Publisher identity and admission

Publisher admission fails closed unless an owner-provisioned verifier is configured. The identity profile and host configuration are documented in `IDENTITY_PROFILE_V1.md` and `IDENTITY_TRANSPORT_V1.md`.

The authenticated publisher ingress uses mutual TLS to bind a client certificate to a participant PID, then requires proof of possession of the active owner-issued Ed25519 credential. The server assigns the publisher identity and proof reference; clients cannot substitute them. Revocation is checked through the configured owner-controlled status source.

GraphQL publication is not an alternate unauthenticated path. The in-process GraphQL resolver rejects publication because it does not itself own the authenticated participant session and connection-bound challenge.

## Distributed transport

The optional py-libp2p GossipSub service runs under the existing RP13 host process. It uses an owner-provisioned persistent libp2p seed, explicit trusted peer IDs, configured topic subscriptions, and a strict federation validator. The authenticated libp2p peer ID identifies the transport node; it does not replace participant identity.

Remote events are independently checked for trusted transport peer, publisher credential/proof, event signature, topic, audience, purpose, expiry, and revocation before being admitted into local history. GossipSub propagation is not a network-wide delivery guarantee, and local acceptance is not a peer receipt.

## Runtime and deployment boundaries

The Graph runtime is created alongside the existing RP13 engine, Resource Engine, and map runtime in `lweb13_bus.py`; it does not create a second RP13 engine, topology database, or independent daemon. GossipSub is opt-in and starts only when the required owner-provisioned identity, topic, and trusted-peer settings are supplied.

The Python GraphQL module builds an executable `graphql-core` schema and binds resolvers to the in-process runtime. It does not open an HTTP or GraphQL WebSocket listener. An embedding gateway must provide network serving and enforce its own authenticated request/session context. This README does not claim that a GraphQL WebSocket endpoint is implemented.

## Verification status

The repository includes unit tests for runtime admission, bounded history, cursor behavior, subscription replay/live ordering, overflow handling, identity verification, and transport adapters. The two-node libp2p integration test is separate from adapter unit tests. Consult the current GitHub Actions runs for actual pass/fail status; source presence alone is not a passing test result.
