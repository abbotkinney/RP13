# LWeb Graph API

Status: API contract draft for implementation and conformance review.

This API exposes LWeb Graph's decentralized pub/sub, peer discovery, and topology capabilities to applications. GossipSub is an internal LWeb Graph mechanism; it is not exposed as a separate daemon or wire protocol.

## Layer boundaries

- Unified RP13 engine: canonical frame processing and wire execution.
- LWeb Graph: peer messaging, topic propagation, subscription fan-out, duplicate suppression, peer scoring, and graph-level discovery.
- Topology: directional reachability observations and route knowledge.
- LWeb Resource Engine: resource names, identities, descriptors, revisions, dependencies, and resolution.
- GraphQL API: application-facing interface to graph capabilities. It does not replace the graph or RP13.
- GraphQL Mesh: optional federation/composition layer for capable gateways and application hosts. Constrained LoRa nodes do not need GraphQL Mesh.

MQTT remains an available integration path; this API does not replace it.

## Operations

- `publish`: submit a signed event to a topic.
- `graphQuery`: retrieve available retained history for a topic.
- `openSubscription`: create a server-side subscription and receive a subscription ID.
- `graphEvents`: stream history and then live deliveries for that subscription.
- `closeSubscription`: close the server-side subscription.
- `discover`: retrieve candidate peers and their declared/observed capabilities.
- `topology`: retrieve the current topology projection.

There is deliberately no public message ID field. Duplicate suppression is an internal graph concern based on a canonical event representation and a bounded deduplication window. The canonical byte encoding and hash algorithm must be frozen in the implementation profile before independent implementations claim interoperability.

## Delivery semantics

Publish statuses mean:

- `ACCEPTED_LOCAL`: validated and admitted by the local graph.
- `ACCEPTED_BY_PEER`: at least one remote peer acknowledged receipt.
- `REJECTED`: local admission failed.

A peer receipt is not proof of network-wide propagation or application execution.

Subscription phases mean:

- `HISTORY`: retained events are being delivered.
- `HISTORY_COMPLETE`: the available retained-history segment has ended; it does not claim complete network history.
- `LIVE`: live graph events are being delivered.
- `CLOSED`: the subscription has ended.

A server may have no history, partial history, or no history capability. It must report partial results honestly; it must not imply that a history query represents every event ever published.

## Payload and time encoding

- `Bytes` is unpadded base64url at the GraphQL JSON boundary.
- `DateTime` is RFC 3339 UTC or an explicit offset.
- `GraphCursor` is opaque and server-issued. Clients must not parse it or treat it as an event ID.
- Topic namespace and name are separate fields. Their canonical syntax and authorization rules are implementation-profile requirements and must be consistent across peers.

## Directional reachability

For a `GraphPeer.reachability` entry, the enclosing `GraphPeer.peerId` is the observer and `targetPeerId` is the target:

- `FORWARD`: the observer can reach the target.
- `REVERSE`: the target can reach the observer, but the observer has not established forward reachability.
- `BIDIRECTIONAL`: both directions have been verified.
- `UNKNOWN`: an edge or relationship is known, but direction is not established.

For `TopologyLink`, `fromPeerId` and `toPeerId` use the same convention. A reverse-only link must never be selected as a forward route.

## Security requirements

1. Verify publisher proof and topic policy before forwarding an event.
2. Discovery is not authentication; authentication is not authorization.
3. Do not grant membership or write access merely because a peer is reachable.
4. Enforce payload, topic, subscription, history, and rate limits.
5. Reject expired events and malformed proofs.
6. Keep transport identity, peer identity, publisher identity, and resource ownership distinct unless an explicit verified binding exists.
7. Do not expose secrets or signing keys through this API.
8. Bound deduplication memory and define replay behavior in the implementation profile.

GraphQL authentication is supplied by the hosting gateway/transport. The schema does not invent a universal credential format.

## Resource Engine relationship

Graph events may announce resource changes or carry resource references, but the Graph API does not create a second resource catalog. Resource identity and resolution remain with the existing LWeb Resource Engine. A resource reference must resolve through that engine and its installed namespace policy.

## Implementation status

This directory defines the schema and intended semantics. It is not, by itself, a running GraphQL server. A server adapter must bind these operations to the existing LWeb Graph implementation, topology projection, and Resource Engine. No new RP13 opcode or frame field is introduced by this API.
