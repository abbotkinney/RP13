# LWeb Node SDK Contract

**Status:** architecture contract and implementation plan. This document does not claim that all five APIs or a common SDK are implemented.

## 1. Purpose

The LWeb Node SDK is the common application-facing contract for software running on an LWeb-capable node. It provides one stable entry point to the five agreed initial APIs:

1. Connectivity
2. Topology
3. Graph
4. Resource
5. Assistance

LWeb is machine-first; human-operated tools may use the same APIs under the same identity and authorization rules.

A daemon is the running service that implements an API. The SDK is the client contract used to call those services. The five APIs are logical service boundaries and do not require five separate operating-system processes. Oscar supervises the services; Oscar is not one of the five APIs.

## 2. Non-negotiable boundaries

- RP13 remains the wire protocol and frame-admission authority. The SDK does not define a replacement wire format or bypass the Unified RP13 Engine.
- Application API calls use a host-side service binding. RP13 adapters remain responsible for admitted RP13 frames; the SDK does not send arbitrary JSON over RP13.
- The existing topology map is authoritative for topology and route knowledge. The SDK must not create a second topology database or infer routes from arbitrary graph relationships.
- Graph owns peer messaging, topics, subscriptions, event propagation, and GossipSub integration. GossipSub is internal to the existing RP13 host, not another daemon.
- Resource owns canonical lweb:// identity, RID/CID, manifests, revisions, dependency checks, and local resolution.
- GraphQL Mesh remains optional and above the APIs. It is not required on constrained nodes and does not replace Graph, Topology, or Resource.
- MNPO v3 carries opaque 13-byte or 19-byte RP13 frames over configured UDP peers. It is not a general IP tunnel and is not currently wired into the Unified RP13 Engine receive path or live topology map.
- The optional WireGuard link is an IP tunnel. Its rendezvous mechanism assists direct peer endpoint discovery; it does not relay application traffic.
- MQTT may remain an integration adapter; it is not a required SDK transport.
- No public message ID is introduced. Graph cursors remain opaque continuation positions, not message identifiers.

## 3. Intended package shape

The intended TypeScript package name is @lweb/node. It is a facade over API-specific clients, not a second network runtime.

Example shape (illustrative only):

    const node = await LWebNode.connect({
      endpoint: "http://127.0.0.1:<configured-port>",
      credentials: credentialProvider,
    });

    const status = await node.connectivity.status();
    const map = await node.topology.snapshot();
    const resource = await node.resources.resolve("lweb://...");
    const result = await node.graph.query({
      topic: { namespace: "site", name: "sensors" }
    });

    await node.close();

The placeholder endpoint is deliberate: the repository does not currently expose one unified five-API listener or a finalized port for it.

The facade exposes five namespaces: node.connectivity, node.topology, node.graph, node.resources, and node.assistance.

An unavailable API must fail explicitly with API_NOT_AVAILABLE. The SDK must not silently emulate it with mock data.

## 4. API ownership and initial method surface

| API | Owns | Initial SDK methods | Current repository evidence |
|---|---|---|---|
| Connectivity | Link lifecycle, peer paths, transport status | status(), listLinks(), openLink(), closeLink(), probePeer() | MNPO v3 and optional WireGuard implementations exist; both are off by default. MNPO receive is not integrated with the RP13 engine/map. No common Connectivity API exists yet. |
| Topology | Authoritative map, observations, directional reachability, route resolution | snapshot(), getNode(), getLinks(), resolveRoute(), watch() | Shared map runtime and Graph read-only projection exist. Existing read-only HTTP endpoint exposes paginated topology. A complete route-resolution SDK contract is not present. |
| Graph | Peer events, topics, subscriptions, GossipSub | publish(), query(), discover(), subscribe(), closeSubscription() | In-process runtime, GraphQL schema/resolvers, authenticated publisher ingress, and optional GossipSub exist. Existing TypeScript package is Graph-only and requires GraphQL HTTP; subscriptions require GraphQL WebSocket. |
| Resource | Canonical identity, manifests, local resolution and integrity | resolve(), getManifest(), list(), publishLocal(), syncStatus() | Resource Engine, local library, manifest validation and inventory comparison exist. Existing read-only HTTP list returns manifest metadata. Peer/gateway fetching is not implemented in the Resource Engine. |
| Assistance | Capability discovery and bounded help-work lifecycle | request(), findHelpers(), offer(), accept(), get(), reportProgress(), complete(), verify(), cancel(), subscribe() | No complete Assistance API or lifecycle implementation was found in the inspected repository paths. |

The current TypeScript package at sdk/typescript is named @lweb/graph. It must not be described as the shared LWeb Node SDK. Preserve its working Graph client and tests while extracting/reusing it beneath @lweb/node; do not break existing imports as part of the first contract change.

## 5. API contracts

### 5.1 Connectivity

Connectivity reports and controls actual transport links. Results distinguish a configured peer, authenticated peer, reachable peer, and usable route.

A link record carries a stable local link reference, peer reference, transport kind, lifecycle state, direction/reachability evidence, observed time, optional expiry, and authorization state.

openLink accepts a configured peer reference and a named installed transport profile. It must not accept arbitrary remote commands, arbitrary bind addresses, or caller-supplied cryptographic identities. Credentials and peer allowlists are provisioned by node policy.

Transport capabilities are explicit:
- MNPO carries opaque RP13 frames only.
- WireGuard can provide IP reachability within its configured tunnel policy.
- A configured or authenticated transport does not by itself prove application reachability.

### 5.2 Topology

Topology reads and resolves against the existing authoritative map. It preserves directional semantics: forward, reverse, bidirectional, or unknown. It reports evidence and freshness behind a link.

resolveRoute(target) returns either a currently supported route candidate with evidence and expiry, or a typed no-route/ambiguous result. It must never infer a transport route from a resource dependency, geographic proximity, an unverified MNP claim, or an arbitrary graph edge.

Topology observation is not authorization. A reachable peer is not automatically trusted to publish, fetch, execute, or assist.

### 5.3 Graph

Graph retains the current Graph runtime semantics and schema. Subscription history boundaries, opaque topic-scoped cursors, bounded history/queues, publisher admission, duplicate suppression, and GossipSub validation remain authoritative.

The SDK preserves the distinction between local acceptance, peer propagation/receipt evidence, and end-to-end application completion. A successful local publish is not a delivery guarantee. The SDK must not expose an invented public message ID.

### 5.4 Resource

Resource names are canonical lweb:// names. RID identifies the canonical resource name; CID identifies the bytes. The SDK exposes manifest metadata and content integrity separately.

resolve(name) reports whether a resource is locally available and verified. It must not imply that a remote resource can be fetched until a real peer/gateway fetch adapter exists. A missing local object returns a typed not-found/not-local result rather than a fabricated body.

Publication uses the Resource Engine namespace policy, signature verifier, revision monotonicity, dependency validation, and configured size limits. The SDK does not invent a generic unrestricted write path.

### 5.5 Assistance

Assistance is a request/offer/accept/work/verify lifecycle. Its detailed contract is in LWEB-ASSISTANCE-API.md. It is not remote shell, unrestricted RPC, or an implicit grant of node ownership.

## 6. Common request and response rules

Every API operation uses a versioned operation/schema, authenticated caller identity supplied by the node's configured identity provider, explicit authorization, bounded input/time/result sizes, typed results or stable typed errors, and audit records for state-changing operations.

The SDK must not accept caller-provided identity claims as proof of identity. The local daemon/host binds the authenticated transport/session to the principal.

Common error envelope:

    type LWebError = {
      code: string;
      message: string;
      retryable: boolean;
      requestRef?: string;
      details?: Record<string, unknown>;
    };

Initial stable error codes:
- UNAUTHENTICATED
- UNAUTHORIZED
- API_NOT_AVAILABLE
- NOT_FOUND
- CONFLICT
- INVALID_ARGUMENT
- RESOURCE_EXPIRED
- ROUTE_NOT_FOUND
- ROUTE_AMBIGUOUS
- PEER_UNREACHABLE
- TRANSPORT_UNAVAILABLE
- CAPABILITY_MISSING
- LEASE_EXPIRED
- RATE_LIMITED
- DEADLINE_EXCEEDED
- INTEGRITY_FAILURE
- INTERNAL

Error details are diagnostic data, not instructions. Secrets, private keys, bearer tokens, and sensitive payloads must not appear in errors or audit logs.

## 7. Transport and deployment model

The SDK contract is transport-independent. The first host implementation may use a local authenticated HTTP service binding, but that is a deployment choice, not a new RP13 wire protocol.

- Local host applications call the node's configured service endpoint.
- Remote host applications require an explicitly configured authenticated path, such as a policy-approved WireGuard path or authenticated gateway.
- Graph subscriptions use the currently implemented GraphQL WebSocket adapter until a shared service transport is implemented.
- Constrained nodes do not need Node.js, GraphQL Mesh, or the TypeScript SDK. They implement relevant native service/adapter contracts and RP13 frame behavior.
- Health reports implementation and readiness per API.

A node can implement only APIs appropriate to its hardware. The facade exposes capability discovery so applications can check availability before calling an API.

## 8. Readiness and versioning

The SDK exposes a capability document with SDK contract version; API name and contract version; implementation state (implemented, partial, unavailable); supported operations and transports; limits; and required identity/authentication profile.

An operation absent from the advertised capability set is unavailable. Do not infer support from a transport being online.

API schema evolution is additive within a contract version. Breaking changes require a new API contract version and explicit compatibility period. RP13 wire compatibility is governed separately by the pinned RP13 conformance contract.

## 9. Implementation gates

1. Freeze API ownership and method map after review.
2. Define machine-readable schemas and shared error/capability types.
3. Extract the current Graph client without breaking @lweb/graph; add the @lweb/node facade.
4. Implement Topology and Resource SDK adapters only against existing host surfaces; expose current read-only/local-only limits.
5. Define and implement Connectivity control only after host integration and lifecycle semantics are verified.
6. Implement Assistance only after capability authority, durable state, lease/recovery, and audit requirements are tested.
7. Add cross-language conformance fixtures so TypeScript, Python host services, and constrained-node adapters agree.
8. Run package build, unit tests, host integration tests, and RP13 conformance tests. An SDK unit test is not proof of physical transport interoperability.

## 10. Source inspection basis

Inspected 2026-12-24 at repository main, commit d0196d80a226d4cd4c41337cd598926e4c01e18a:

- sdk/typescript/README.md, package.json, src/index.ts, and both SDK tests;
- lweb_graph/README.md, schema.graphql, runtime.py, and topology.py;
- lweb/graphql/README.md and lweb/graphql/openapi/lweb-health.openapi.json;
- lweb_server.py and lweb13_bus.py;
- mnp/README.md, MNP-OVERLAY-V3.md, and WIREGUARD-LINK.md;
- lweb/map/MNP-ADAPTER.md;
- lweb_resource_engine.py and lweb_resource_sync.py.

This is source inspection and a contract proposal. No claim is made that all five APIs are implemented, one unified endpoint exists, or the SDK has passed a build or integration test.
