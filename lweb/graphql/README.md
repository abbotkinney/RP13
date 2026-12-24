# LWeb GraphQL Federation adapter

This directory is the read-only GraphQL Mesh v2 integration of the existing
unified RP13/LWeb repository.

## Boundary

- RP13 remains the only wire protocol and the authority for frame admission.
- The LWeb Resource Engine remains authoritative for `lweb://` names, manifests,
  publisher verification, revisions, schemas and resolution.
- The LWeb map runtime remains authoritative for topology projection.
- GraphQL Mesh is an optional application-facing federation layer. It does not
  become a second engine, resource resolver, topology database or transport.
- Constrained LoRa/embedded nodes do not run Node.js or GraphQL Mesh.
- This adapter is query-only. It does not expose RP13 frame submission,
  WEB_ACTION, resource publication, peer authorization or routing mutations.

## Live LWeb subgraph

The OpenAPI contract maps three gateway read surfaces:

- `GET /v1/health` — gateway health and capabilities.
- `GET /v1/topology` — bounded page of nodes, links, observations and MNP status
  from the existing `LWebMapRuntime`.
- `GET /v1/resources` — bounded page of latest manifest metadata from the existing
  `LWebResourceEngine`; resource bodies and signature bytes are never returned.

Both collection endpoints accept `offset` and `limit`. The maximum page size is
500 and the maximum offset is 1,000,000. Invalid parameters return HTTP 400.
Topology observations never grant authorization or routing permission. The
RPJ gateway refreshes the same map runtime after successful frame application.
The read endpoints are loopback-only when no session issuer is configured. For
non-loopback binds, a valid RPJ bearer token with the `read` scope is required.
The OpenAPI contract documents optional bearer security; the no-auth alternative
is valid only on loopback. Keep the default loopback bind unless remote access is
intentionally configured.

## Requirements and commands

GraphQL Mesh v2 currently requires Node.js >=22.18.0.

From this directory:

```sh
npm install
npm test
npm run compose
npm run gateway
```

Run the Python endpoint tests from the repository root:

```sh
python -m unittest discover -s tests -p test_lweb_graphql_views.py
```

The compose command writes `supergraph.graphql` locally. Start the local GraphQL
API with `npm run gateway`; Hive Gateway listens on `http://127.0.0.1:4000/graphql`
by default. The gateway binds only to loopback, enables query depth/token limits,
field-suggestion blocking and rate limiting. Set
`LWEB_BASE_URL` before composing when the gateway is not at the default
address:

```sh
LWEB_BASE_URL=http://127.0.0.1:8099 npm run compose
```

The Mesh subgraph schema is composed from the checked-in OpenAPI contract.
The RP13/LWeb gateway must be running and reachable when the GraphQL API is
queried. For a remote RP13 gateway, set `LWEB_API_TOKEN` to a short-lived RPJ
session token carrying the `read` scope; the Mesh OpenAPI subgraph forwards it.
The GraphQL service intentionally has no public bind option in this starter.
Use an authenticated reverse proxy if remote access is later required, and
configure an exact `LWEB_GRAPHQL_CORS_ORIGIN`.

## Next integration work

1. Add a separately deployable Federation gateway runtime for capable hosts.
2. Add authorization-aware GraphQL context propagation before exposing any
   non-public resources or operations.
3. Add integration tests against a real RP13 engine and persistent resource
   library, including signed-manifest verification and pagination under load.

Do not add RP13 opcodes, frame fields, transport envelopes or routing semantics
for GraphQL. Do not vendor or fork the GraphQL Mesh monorepo here; consume its
published MIT-licensed packages.
