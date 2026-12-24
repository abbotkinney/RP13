# LWeb Graph API

Status: In-process runtime and executable GraphQL schema/resolvers are implemented and attached to the RP13 host runtime. HTTP/WebSocket GraphQL serving and authenticated peer transport integration remain incomplete.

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

History cursors are monotonic per topic and remain valid when the bounded in-memory history evicts older events. If a cursor predates the oldest retained event, `historyComplete` is false and `partialReasons` includes `cursor-precedes-retained-history`; clients can then distinguish an empty result from an evicted history gap.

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

`graphql.py` builds an executable `graphql-core` schema from `schema.graphql` and binds Query, Mutation, and Subscription resolvers to an existing `LWebGraphRuntime`. When the optional Graph dependencies are installed and the host starts with `--anchors`, `lweb13_bus.py` attaches that schema as `GRAPHQL_SCHEMA` in the host process. It is an in-process GraphQL executor binding, not an HTTP or WebSocket server; the embedding gateway remains responsible for network serving and authentication. Unsupported discovery/topology filters and subscription history replay fail explicitly rather than silently returning misleading data. No new RP13 opcode or frame field is introduced by this API.

## Internal GossipSub adapter

`gossipsub.py` now provides the first executable transport adapter over py-libp2p
GossipSub v1.2. It installs a per-topic validator before subscribing, rejects a
locally submitted event before publish, and exposes received admitted bytes to the
Graph event handler. The adapter is owned by LWeb Graph; it does not define a
separate wire protocol or launch a second daemon.

The adapter intentionally requires two profile callbacks:

- `topic_name(topic_ref)` maps the API's namespace/name pair to the GossipSub topic
  string. The canonical topic grammar is not frozen in this repository.
- `validate_event(topic_ref, bytes, peer_id)` performs the Graph event's complete
  admission policy. It must verify the event encoding, publisher proof, topic
  authorization, expiry, size and replay/deduplication policy before returning
  true. A missing or failing validator rejects the message.

This separation is deliberate: the Graph API schema does not yet freeze a
canonical signed-event encoding or publisher credential trust source. The adapter
must not invent either. py-libp2p topic validators run before GossipSub forwards a
received message; the adapter also applies the same admission callback to local
publishes. See the official
[py-libp2p PubSub API](https://py-libp2p.readthedocs.io/en/stable/libp2p.pubsub.html).

Install the optional dependency set with:

```sh
python -m pip install -r requirements-graph.txt
```

The RP13 host supervisor owns process lifecycle. The read-only topology projection is implemented in topology.py. It consumes
the existing LWebMapRuntime snapshot, projects only explicitly recognized transport
observations, preserves one-way versus verified bidirectional reachability, and
uses map node references rather than pretending they are libp2p peer IDs or
participant PIDs.

The remaining integration work is to attach the GossipSub adapter to the RP13 host
supervisor, bind admitted events to Graph retention/subscription state, source
discovery from authenticated live peers, and expose the schema through real
GraphQL resolvers and HTTP/WebSocket endpoints. Until those bindings and two-peer
tests are complete, this is an executable GossipSub transport component plus a
tested-shape topology projection—not a complete decentralized Graph service.

## Identity contract alignment

The publisher fields use participant identity references rather than a guessed
key-ID/signature tuple: publisher PID, credential reference, proof reference, and
proof profile. This matches the *proposed* L-Web Identity, Capability &
Authorization Message Contracts v0.1. That Notion contract explicitly leaves
canonicalization, signature algorithms, key identifiers, proof formats, and
trust-anchor discovery open. These fields are therefore references for a future
approved verifier, not a claim that the credential system is implemented or
ratified. The Graph runtime must fail closed until an approved proof verifier is
provided.

The topology projection uses map node references, not libp2p peer IDs or
participant PIDs. Graph peer discovery remains a separate source and must not
promote a map observation into an authenticated participant.


## Publisher identity verifier

`identity.py` provides the Graph admission verifier and one-use challenge store. It enforces the owner-configured Network Owner root and issuer delegation hierarchy, issuer namespace, credential status and validity, profile allowlisting, credential/PID/reference binding, audience and purpose binding, proof freshness, one-use challenge consumption, and fail-closed revocation checks. Configure it as the Graph runtime's `validate_event` callback.

The cryptographic profile is deliberately an explicit adapter contract. A deployment must supply an owner-approved profile adapter that verifies credential signatures against the configured issuer public key and proof-of-possession signatures against the credential key. It must also supply owner-controlled issuer public keys, credential/proof reference resolvers, and an authoritative revocation checker. There is no permissive default, implicit trust, generated root key, or fallback profile. Until those production dependencies are configured, Graph publishing remains closed. This respects the identity message-contract decision gate: canonical serialization, signing algorithm, trust-anchor discovery, and credential format are not selected by this repository.

Issuer authorities are configuration, not self-asserted credential data. A delegated issuer must be explicitly configured beneath the Network Owner root with its own bounded namespace and permitted profile set; a credential cannot delegate issuer power to itself. The configured audience must identify the receiving Graph enforcement point. Challenge issuance and proof completion must occur over the authenticated session that owns the participant PID.


## RP13 L-Web Identity Profile v1.0

The cryptographic publisher profile is lweb-ed25519-v1, specified in IDENTITY_PROFILE_V1.md and implemented in identity_profile_v1.py. It uses Ed25519, SHA-256 content references, strict fixed-order length-prefixed binary signing transcripts, a signed PID-to-subject-key credential, and an audience/purpose-bound one-use proof-of-possession challenge. Ed25519LWebIdentityProfileV1 implements the verifier contract used by PublisherProofVerifier. issue_credential and create_proof provide signing operations. Issuer private keys remain in owner-controlled secret storage. This change does not generate a production root key or claim a live credential/revocation registry exists. Tests use real Ed25519 keys and signatures.

## Authenticated publisher ingress v1

`identity_transport.py` and the RP13 host now provide a separate mutual-TLS
WebSocket publisher endpoint. It is opt-in and starts only when the host receives
all four owner-provisioned TLS inputs: server certificate, private key, client
CA bundle, and a SHA-256-DER-certificate-fingerprint-to-participant-PID map.
The endpoint is separate from the existing binary RP13 socket and read-only
topology feed.

A client certificate is first validated by TLS and mapped to a PID by the
owner-controlled map. The endpoint issues a fresh challenge only on that
authenticated connection. The client must then prove possession of the Ed25519
key in its active owner-issued credential. The server assigns the publisher PID
and proof reference; the client cannot override them. The shared
`PublisherProofVerifier` remains the final admission check, including
issuer-signature validation, credential status, audience/purpose, proof
signature, expiry, single-use challenge, and fail-closed revocation.

GraphQL publication is deliberately disabled because the in-process GraphQL
executor has no authenticated participant session or connection-bound challenge.
Queries, discovery, topology, and subscriptions remain available to an embedding
gateway. Do not expose an alternate unauthenticated mutation path.

See [IDENTITY_TRANSPORT_V1.md](IDENTITY_TRANSPORT_V1.md) for startup flags,
owner-provisioned configuration, and the JSON WebSocket exchange. The
end-to-end transport tests create temporary X.509 certificates with OpenSSL and
use real PyNaCl Ed25519 issuer and participant keys. They cover valid publication,
unmapped certificates, invalid signatures, PID substitution, replay, expiry,
revocation, and attempts to reuse a challenge across connections. No production
credentials, private keys, certificates, or participant mappings are generated.

## Distributed Graph transport

The host can optionally attach a real py-libp2p GossipSub v1.2 service to the
Graph runtime. It uses a persistent owner-provisioned 32-byte libp2p identity
seed, explicit trusted peer IDs, bootstrap multiaddrs, and configured
`namespace/name` topics. py-libp2p's Trio lifecycle runs in a dedicated thread
and is bridged into the host's asyncio runtime.

Federated events include the full Ed25519 proof and a second participant
signature over the complete event and proof. The receiving node independently
checks the peer allowlist, credential issuer and status, participant proof,
event signature, audience, purpose, and validity window before adding the event
to its own history. The participant event signature prevents a relay from
changing the payload or event metadata. The node's libp2p peer ID is a
transport identity, not a participant PID.

See [IDENTITY_TRANSPORT_V1.md](IDENTITY_TRANSPORT_V1.md) for the GossipSub
startup flags and trust requirements. The real two-node integration test uses
two actual libp2p hosts and a live TCP connection; the adapter unit tests remain
separate and do not stand in for the integration test.
