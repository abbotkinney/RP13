# @lweb/node

Machine-first TypeScript SDK facade for the five initial LWeb APIs.

## Install and build

From the repository root:

```sh
npm install
npm run build:sdk
npm run test:sdk
```

The repository root declares npm workspaces for `sdk/typescript` and `sdk/node`. The existing `@lweb/graph` package remains intact and is a dependency of this package.

## Connect

```ts
import { LWebNode } from "@lweb/node";

const node = LWebNode.connect({
  baseUrl: "http://127.0.0.1:8099",
  graph: {
    httpUrl: "http://127.0.0.1:4000/graphql",
    websocketUrl: "ws://127.0.0.1:4000/graphql",
  },
  headers: () => ({ authorization: `Bearer ${getReadToken()}` }),
});

const health = await node.health();
const topology = await node.topology.snapshot();
const manifests = await node.resources.listAll();
const events = await node.graph.query({
  topic: { namespace: "site", name: "sensors" },
  limit: 50,
});

await node.close();
```

The GraphQL URLs above are examples and must match the deployed GraphQL Mesh/Graph host. They are not inferred from the RPJ gateway URL.

## Implemented bindings and limitations

| Namespace | SDK binding | Current host surface |
|---|---|---|
| `topology` | `page()`, `snapshot()` | Read-only `GET /v1/topology`; snapshot pagination checks map revision consistency. |
| `resources` | `page()`, `listAll()`, `getManifest()`, `resolve()` | Read-only `GET /v1/resources`; resolve returns manifest metadata only. It does not fetch content. |
| `graph` | `publish()`, `query()`, `discover()`, `subscribe()` | Reuses `@lweb/graph`; configure the GraphQL HTTP endpoint and WebSocket endpoint separately. |
| `connectivity` | Typed namespace and method stubs | Explicitly returns `API_NOT_AVAILABLE`; current MNPO and WireGuard implementations are not exposed through one host API. |
| `assistance` | Typed namespace and method stubs | Explicitly returns `API_NOT_AVAILABLE`; the service has a specification but no host implementation. |

`capabilities()` reports client bindings separately from host readiness. A configured endpoint is not proof that the remote service is healthy; call `health()` and the relevant operation.

## Architectural rules

- RP13 remains the wire protocol; this SDK does not send JSON over RP13.
- Topology reads the existing authoritative map and does not create a second graph or infer routes from arbitrary edges.
- Graph reuses the existing Graph client and Graph runtime semantics. Cursors are opaque continuation values, not public message IDs.
- Resource identity and manifests remain owned by the Resource Engine. The current HTTP surface does not expose resource-body fetch or peer synchronization.
- GraphQL Mesh is optional and is not required on constrained nodes.
- The SDK does not grant authority. The host remains responsible for authenticating the caller and enforcing policy.
