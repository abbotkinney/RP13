# L-Web Graph Authenticated Publisher Transport v1

This endpoint is a dedicated, optional publisher-ingress channel. It does not
change the RP13 binary WebSocket, UDP framing, topology snapshot WebSocket, or
GraphQL query schema.

## Trust boundary

The endpoint requires mutual TLS. The host validates the client certificate
against the configured client CA, then computes SHA-256 over the DER certificate
and looks up that lowercase 64-character fingerprint in an owner-provisioned
JSON map. The map value is the participant PID. Certificate subject names,
transport peer IDs, display names, and client-supplied PIDs are never identity
assertions.

The certificate mapping authenticates the transport session; it does not
replace L-Web identity. Every publication must additionally carry a fresh
Ed25519 proof-of-possession for an owner-issued `lweb-ed25519-v1` credential.
The existing PublisherProofVerifier checks issuer signature, PID, namespace,
credential lifetime and status, audience, purpose, challenge, proof signature,
and definitive non-revocation. Unknown or unavailable revocation status denies.

## Startup

All four transport options are required together, in addition to
`--anchors` and `--graph-identity-config`:

- `--graph-identity-tls-cert`: server certificate PEM.
- `--graph-identity-tls-key`: server private key PEM; filesystem mode must
  exclude group and other access.
- `--graph-identity-client-ca`: CA bundle that validates client certificates.
- `--graph-identity-client-map`: owner-managed JSON object mapping certificate
  SHA-256 fingerprints (DER, lowercase hex) to participant PIDs.

The listener defaults to `127.0.0.1:8768`; configure
`--graph-identity-host` and `--graph-identity-port` to bind elsewhere. The
listener is not started unless all four TLS options are supplied. Missing
identity trust or TLS configuration leaves network publisher ingress closed.

Example client-map shape (values are deployment-owned; this is not a template
with generated identities):

```json
{
  "<64 lowercase hex characters: SHA-256 of client certificate DER>": "<owner-issued participant PID>"
}
```

The map must be a regular, non-symlink file and not group- or world-writable.
The server private key must be a regular, non-symlink file and not accessible
by group or others. The operator is responsible for provisioning and rotating
the CA, certificates, and mapping.

## WebSocket protocol

All messages are UTF-8 JSON text frames. The server first sends:

```json
{"type":"authenticated","participantPid":"<mapped PID>","transport":"mutual-tls"}
```

The client requests a challenge:

```json
{"type":"challenge_request"}
```

The server responds with a connection-bound challenge containing
`challengeId`, `participantPid`, `audience`, `purpose`, `nonce`,
`issuedAt`, and `expiresAt`. Purpose is fixed by the verifier to
`lweb.graph.publish`.

The client creates a signed proof using the private Ed25519 key associated with
the referenced active credential. It then signs the complete event and proof
together with `sign_graph_event`; this second signature prevents an intermediary
from reusing a valid proof to alter the event body. The client sends:

```json
{
  "type": "publish",
  "event": {
    "topic": {"namespace": "example", "name": "events"},
    "kind": "note",
    "payload": "<unpadded base64url payload>",
    "contentType": "text/plain",
    "createdAt": "2026-12-24T12:00:00Z",
    "publisherPid": "<mapped PID>",
    "eventSignature": "<participant signature over the complete event and proof>"
  },
  "proof": {
    "challengeId": "<server challenge ID>",
    "participantPid": "<mapped PID>",
    "credentialRef": "<owner-issued credential reference>",
    "audience": "<exact configured audience>",
    "purpose": "lweb.graph.publish",
    "nonce": "<server challenge nonce>",
    "issuedAt": "<exact challenge issuedAt>",
    "expiresAt": "<exact challenge expiresAt>",
    "proofProfile": "lweb-ed25519-v1",
    "participantSignature": "<canonical unpadded base64url Ed25519 signature>"
  }
}
```

The host verifies that the signed `publisherPid` equals the PID mapped from the
authenticated certificate, then assigns its opaque proof reference. The client
cannot choose that reference. The challenge must have been issued on the same live
connection; the global ChallengeStore additionally enforces exact field
matching, expiry, and one-time use. A disconnected session's challenge cannot
be used on a later connection. The proof resolver entry exists only while that publish operation is being
verified. Event timestamps are normalized to UTC before the event is stored or
federated.

Success returns `publish_result` with the local receipt. Rejections return a
bounded `rejected` reason. A client certificate not in the owner map is closed
with policy code 1008.


## Distributed GossipSub

The optional distributed transport uses the real py-libp2p GossipSub v1.2
router. It runs in a dedicated Trio thread because py-libp2p's service lifecycle
is Trio-based while the RP13 host and Graph runtime are asyncio-based. It is
attached to the existing host; it does not create a second RP13 process.

Enable it only with the authenticated mTLS publisher ingress configured above,
an owner-provisioned persistent 32-byte secp256k1 seed file (mode 0600), an
identity trust configuration, at least one subscribed topic, and an explicit
trusted-peer allowlist:

- `--graph-gossip-key /secure/path/graph-peer.seed`
- `--graph-gossip-host 0.0.0.0` (bind address; use all interfaces when appropriate)
- `--graph-gossip-port 4001`
- `--graph-gossip-advertise /ip4/198.51.100.20/tcp/4001` (externally reachable address, without `/p2p`; repeat for multiple interfaces or NAT mappings)
- `--graph-gossip-topic example/events` (repeat for each topic)
- `--graph-gossip-peer /ip4/192.0.2.10/tcp/4001/p2p/<peer-id>` (repeatable)
- `--graph-gossip-trusted-peer <peer-id>` (repeatable; must include each bootstrap peer)

A peer's libp2p identity authenticates the transport node and is checked against
the explicit trusted-peer list. It is not treated as the participant PID.
Publisher credentials, proof-of-possession, revocation, and a separate
participant event signature are verified independently at each receiving node.
The participant event signature covers the complete event body and proof, so a
relay cannot substitute payload, topic, timestamps, or publisher identity.

Federation envelopes carry the full proof and signed event. Receiving nodes
validate before GossipSub forwarding and again before inserting the event into
their own bounded history. Remote proof verification checks credential issuer,
participant key, proof validity window, audience/purpose, revocation, and event
signature. The origin node's one-use local challenge is not incorrectly assumed
to exist in another node's challenge store; the signed, time-bounded participant
proof and event signature are independently checked at each peer. Event digests
exclude the host-local opaque proof reference and include the participant event
signature, so changing that reference cannot bypass duplicate suppression.

Topics are mapped to stable SHA-256-derived GossipSub names to avoid delimiter
ambiguity. All participating nodes must use the same federation audience value in their identity trust configuration; a node-specific audience will correctly cause remote proof rejection. Nodes must subscribe to the same `namespace/name` topics. Bootstrap
multiaddrs must include `/p2p/<peer-id>` and every bootstrap peer must also be
explicitly trusted. Missing identity trust, persistent peer key, topics, or
trusted peer configuration leaves the GossipSub service disabled or fails
startup closed.

The real two-node integration test starts two libp2p hosts on loopback, connects
them over TCP, establishes a GossipSub mesh, publishes a participant-signed
event on node A, and asserts that node B independently verifies and stores it.
No in-memory PubSub substitute is used in that integration test.

## GraphQL

GraphQL remains an in-process schema binding. Its publish mutation is
intentionally disabled: there is no authenticated participant session or
connection-bound challenge in a generic GraphQL execution context. Network
publication must use this mTLS endpoint. Query, discovery, topology, and
subscription resolvers remain read-oriented.

## Verification

`tests/test_identity_transport.py` creates temporary real X.509 CA/server/client
certificates with OpenSSL and real Ed25519 issuer and participant keys with
PyNaCl. It exercises authenticated publication, unknown client certificates,
bad signatures, PID substitution, replay, expiry, revocation, and cross-session
challenge reuse. No production key, certificate, or participant mapping is
generated or committed.
