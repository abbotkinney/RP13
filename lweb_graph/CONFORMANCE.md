# LWeb Graph API conformance requirements

These are required server and client behaviors. A passing schema parse alone is not conformance.

## Schema and lifecycle

- Exactly one GraphQL Mutation root defines publish, openSubscription, and closeSubscription.
- Exactly one Subscription root defines graphEvents.
- A subscription must be opened before graphEvents is consumed.
- Closing a subscription is idempotent from the client perspective.
- The server must expire abandoned subscriptions and release topic/peer resources.
- A stream must not silently switch from HISTORY to LIVE without a HISTORY_COMPLETE boundary when history was requested and is available.
- CLOSED must be terminal.

## Event admission and propagation

- Reject malformed topic references, invalid timestamps, expired events, oversized payloads, invalid signatures, unauthorized publishers, and unsupported content types according to configured policy.
- Verify publisher proof and topic authorization before forwarding.
- Local acceptance and peer receipt must remain distinguishable.
- A peer receipt must never be represented as global propagation or application execution.
- Duplicate events must not be forwarded repeatedly within the configured deduplication window.
- Deduplication must use a canonical event encoding and cryptographic digest fixed by the implementation profile. No public message ID is added to the schema.

## History and cursors

- Cursors are opaque and scoped to the relevant topic/query or subscription.
- Invalid or expired cursors return a structured GraphQL error; they are not silently reinterpreted.
- History results declare partiality and whether the available history segment is complete.
- A node without retention may return no history, but must still support live subscriptions if it advertises that capability.
- Retention limits and maximum query page sizes are enforced server-side.

## Discovery and topology

- Discovery results distinguish verification from authorization.
- Reachability direction is preserved; reverse reachability must not be treated as forward reachability.
- Every reachability observation has an observation time and, when applicable, an expiry.
- Incomplete or partitioned topology is marked incomplete with reasons.
- Discovery never grants membership, relay permission, publisher authority, or resource ownership.

## Resource Engine integration

- A resource event is only a graph event until the Resource Engine validates its resource reference and policy.
- Graph discovery must not write directly into the Resource Library.
- Resource identity, revision, dependency validation, publisher verification, and resolution remain with the existing Resource Engine.

## Transport and RP13 boundary

- GossipSub is an internal LWeb Graph propagation mechanism.
- The API must not require constrained LoRa nodes to run GraphQL or GraphQL Mesh.
- RP13 frame bytes and opcodes remain unchanged.
- MQTT remains an available adapter/integration and is not removed by this API.
- No transport connection is treated as identity or authorization by itself.

## Required adversarial tests

1. Invalid signature is rejected before propagation.
2. Same canonical event arriving through two peers is delivered once within the deduplication window.
3. Expired event is rejected.
4. A publisher authorized to one topic cannot publish to another.
5. A reachable but unauthorized peer cannot publish.
6. Reverse-only reachability is not selected as a forward route.
7. Stale peer observations expire and are not advertised as live.
8. Cursor from another topic is rejected.
9. History truncation sets partialReasons and does not claim global completeness.
10. Closing a subscription stops delivery and releases server-side state.
11. A client reconnect can resume only with a valid cursor.
12. Resource references are passed to the Resource Engine; the Graph API cannot bypass resource admission.
