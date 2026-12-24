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
the referenced active credential, then sends:

```json
{
  "type": "publish",
  "event": {
    "topic": {"namespace": "example", "name": "events"},
    "kind": "note",
    "payload": "<unpadded base64url payload>",
    "contentType": "text/plain",
    "createdAt": "2026-12-24T12:00:00Z"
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

The host assigns `publisherPid` and an opaque proof reference itself. The client
cannot choose either. The challenge must have been issued on the same live
connection; the global ChallengeStore additionally enforces exact field
matching, expiry, and one-time use. A disconnected session's challenge cannot
be used on a later connection. The proof resolver entry exists only while that
publish operation is being verified.

Success returns `publish_result` with the local receipt. Rejections return a
bounded `rejected` reason. A client certificate not in the owner map is closed
with policy code 1008.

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
