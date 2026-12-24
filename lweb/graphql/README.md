# LWeb GraphQL Federation adapter

This directory is the first, deliberately read-only integration of GraphQL Mesh
v2 with the existing unified RP13/LWeb repository.

## Boundary

- RP13 remains the only wire protocol and the authority for frame admission.
- The LWeb Resource Engine remains authoritative for `lweb://` names, manifests,
  publisher verification, revisions, schemas and resolution.
- The LWeb map runtime remains authoritative for topology projection.
- GraphQL Mesh is an optional application-facing federation layer. It does not
  become a second engine, resource resolver, topology database or transport.
- Constrained LoRa/embedded nodes do not run Node.js or GraphQL Mesh.
- This initial adapter is query-only. It does not expose RP13 frame submission,
  WEB_ACTION, resource publication, peer authorization or routing mutations.

## First vertical slice

The first subgraph maps the existing gateway health endpoint:

- Existing gateway: `GET /v1/health`
- Default gateway URL: `http://127.0.0.1:8099`
- OpenAPI contract: `openapi/lweb-health.openapi.json`
- Mesh configuration: `mesh.config.ts`

The endpoint is implemented by the existing `rp13_rpj_server.py`; this adapter
does not add a replacement HTTP server or alter the gateway.

## Requirements and commands

GraphQL Mesh v2 currently requires Node.js >=22.18.0.

From this directory:

```sh
npm install
npm test
npm run compose
```

The compose command writes `supergraph.graphql` locally. Set
`LWEB_BASE_URL` before composing when the gateway is not at the default
address:

```sh
LWEB_BASE_URL=http://127.0.0.1:8099 npm run compose
```

The gateway must be running and its health endpoint reachable when the
composed graph is queried. Composition can generate the schema from the local
OpenAPI contract without requiring a live gateway response.

## Next integration work

1. Add bounded, read-only HTTP views for the existing topology snapshot and
   admitted resource metadata. Those views must reuse the current map runtime
   and Resource Engine; they must not reconstruct either state model.
2. Extend the OpenAPI contract only after the concrete endpoint shapes and
   authorization behavior are implemented and tested in the Python gateway.
3. Add a separately deployable Federation gateway runtime for capable hosts.
   Keep it optional and outside the embedded/LoRa node footprint.
4. Add integration tests proving that GraphQL reads are observational only
   and cannot bypass RP13 admission, Resource Engine policy, or caller scopes.

Do not add new RP13 opcodes, frame fields, transport envelopes or routing
semantics for GraphQL. Do not vendor or fork the GraphQL Mesh monorepo here;
consume its published MIT-licensed packages.
