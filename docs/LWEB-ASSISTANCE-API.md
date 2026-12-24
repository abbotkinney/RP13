# LWeb Assistance API

**Status:** proposed API contract. No complete Assistance API or request lifecycle implementation was found in the repository paths inspected on 2026-12-24. This document defines the contract to implement; it is not evidence of a working service.

## 1. Purpose

Assistance lets an LWeb node request a capability it does not currently have, discover eligible helpers, and delegate a narrowly scoped task to a selected helper. A helper may be another machine/node or an authorized human operator.

The node remains the owner of its state and policy. Assistance does not transfer ownership, grant general administrative access, or turn a peer connection into permission to act.

## 2. Lifecycle

    REQUESTED
      -> DISCOVERING
      -> OFFERED
      -> ACCEPTED
      -> AUTHORIZED
      -> IN_PROGRESS
      -> COMPLETED -> VERIFIED -> CLOSED

Alternative states: DECLINED, CANCELLED, EXPIRED, FAILED, ESCALATED, RECOVERY_REQUIRED.

State transitions are validated by the Assistance service. A client cannot skip directly from request creation to execution. Acceptance and authorization are separate: accepting an offer does not grant execution authority.

## 3. Initial API surface

- request(input) — create a help request owned by the requesting node.
- findHelpers(requestRef) — return eligible helper candidates with capability evidence and limitations.
- offer(requestRef, offer) — submit an offer to perform the requested capability.
- accept(requestRef, offerRef) — accept one offer; acceptance alone does not authorize actions.
- get(requestRef) — retrieve current state and audit-safe history.
- reportProgress(requestRef, update) — append bounded progress and status.
- complete(requestRef, result) — submit completion evidence for verification.
- verify(requestRef, verification) — owner-side or policy-approved verifier confirms the result.
- cancel(requestRef, reason) — cancel a request or active delegation, subject to cleanup rules.
- subscribe(requestRef, listener) — observe lifecycle changes; subscription is read-only.

The service may also expose policy-controlled decline, escalate, and recover operations. Those must be separately authorized and audited.

## 4. Request model

| Field | Meaning |
|---|---|
| requestRef | Service-generated opaque reference; not a public Graph message ID |
| requester | Authenticated node principal assigned by the host |
| capability | Namespaced capability identifier and required version/range |
| input | Bounded, schema-identified task input or Resource reference |
| constraints | Allowed methods, target scope, resource scope, compute/time limits |
| priority | Policy-bounded scheduling hint; not an authority override |
| createdAt | Service timestamp |
| deadline | Absolute expiry for matching and execution |
| state | Current lifecycle state |
| visibility | Discovery audience under node policy |

Request inputs should reference LWeb resources by canonical name and RID/CID where possible. Large inputs should not be copied into discovery messages.

The requester declares the required outcome, not an unrestricted command line or arbitrary executable payload.

## 5. Capability discovery and offers

A helper advertises capabilities with namespaced capability ID and version; supported input/output schema identifiers; hardware/software prerequisites; current availability and bounded capacity; trust/verification status; supported execution environment; maximum task duration and resource limits; and policy/operator requirements.

Discovery results distinguish:
- capability advertised;
- helper identity verified;
- helper reachable;
- helper authorized for this request;
- helper currently available.

These are separate facts. An advertised capability is not proof of availability or authorization.

An offer identifies the helper, proposed capability/version, expected completion window, resource limits, required permissions, and constraints or exclusions. Offers expire and can be withdrawn.

## 6. Authorization and delegation

Before work begins, the requester or its policy authority issues an explicit, least-authority, expiring delegation bound to:
- requesting principal;
- selected helper principal;
- request reference;
- exact capability and version;
- permitted resource names/RIDs and operation set;
- input/output constraints;
- not-before and expiry;
- maximum execution/time/resource budget;
- delegation depth (zero by default);
- revocation/status reference.

A UCAN-inspired signed capability may be evaluated as the representation, but this document does not select a token format or claim that the existing Graph publisher proof is a delegation system. The current Graph publisher identity profile proves publisher identity/authorization for Graph ingress; it is not general task delegation.

The helper validates the delegation locally before acting. The host fails closed if issuer, signature, scope, audience, expiry, or revocation status cannot be verified.

No wildcard scope such as all resources, all commands, or admin is allowed in the initial profile. A human operator receives the same bounded delegation model as a machine helper.

## 7. Execution and progress

The Assistance service coordinates work; it does not define every capability's execution semantics. A capability implementation declares its own typed input/output schema and sandbox requirements.

Progress updates are append-only, bounded, timestamped, and associated with the request. They may include a stage, percentage where meaningful, short status, and Resource references to logs or intermediate artifacts. They must not expose secrets or unrestricted raw environment data.

A helper may report accepted/queued, started, progress, blocked, partial result, completed with result reference, or failed with stable error code.

The requester can cancel. Cancellation revokes active delegation immediately; the capability runner must stop or enter a bounded cleanup path. If the helper disconnects, the request enters a recoverable state rather than being assumed complete.

## 8. Persistence, leases, retries, and recovery

The service persists lifecycle state before acknowledging state-changing transitions. Request, offer, delegation, progress, and completion records have stable references and append-only audit history.

- Requests and offers have explicit expiry.
- Delegations have a shorter or equal expiry to the request.
- Retry operations are idempotent against the same request/transition reference.
- Duplicate submissions must not start duplicate work.
- A helper restart recovers only work with a still-valid delegation.
- An expired or revoked delegation must never be resumed.
- A requester restart recovers request state and outstanding offers.
- Disconnects trigger bounded retry/backoff and then RECOVERY_REQUIRED or FAILED, according to policy.
- Completion is not equivalent to verification; the requester or configured verifier closes the request.

The persistence backend is an implementation decision. The contract requires durable state and defined crash semantics, not a particular database.

## 9. Security and audit

Every transition is authenticated and authorized. The service records request and transition references; actor principal and role; capability and scope; decision and policy reference; delegation reference and expiry; timestamps; result/resource references; and stable failure/revocation reason.

Audit records must not contain private keys, bearer tokens, full credentials, or secret task payloads.

Human approval is required when node policy marks a capability human-gated, high impact, or outside the helper's existing authority. Human presence is not a substitute for cryptographic identity or explicit scope.

## 10. Initial error codes

- CAPABILITY_NOT_FOUND
- NO_ELIGIBLE_HELPER
- OFFER_EXPIRED
- OFFER_NOT_FOUND
- REQUEST_NOT_FOUND
- INVALID_STATE_TRANSITION
- DELEGATION_REQUIRED
- DELEGATION_INVALID
- DELEGATION_EXPIRED
- DELEGATION_REVOKED
- SCOPE_EXCEEDED
- HELPER_UNAVAILABLE
- REQUEST_EXPIRED
- REQUEST_CANCELLED
- EXECUTION_TIMEOUT
- EXECUTION_FAILED
- RESULT_UNVERIFIED
- RECOVERY_REQUIRED

## 11. Acceptance tests required before implementation is complete

1. A node requests a capability and receives a stable request reference.
2. Discovery excludes helpers without the advertised capability or required version.
3. A helper can offer, decline, or withdraw without changing requester policy.
4. Acceptance does not authorize execution.
5. A delegation scoped to one capability/resource cannot access another.
6. Wrong audience, wrong issuer, tampered scope, expired token, and revoked token all fail closed.
7. Human and machine helpers pass through the same authorization checks.
8. Duplicate accept/start requests do not launch duplicate work.
9. Cancellation revokes authority and stops or bounds cleanup of active work.
10. Helper restart recovers only valid, still-authorized work.
11. Requester restart restores request and offer state.
12. Expiry and disconnect produce deterministic recoverable/terminal states.
13. Completion requires verification before closure.
14. Audit history records each state transition without leaking secrets.
15. All state-changing operations enforce size, time, and rate limits.

## 12. Non-goals

- Remote shell or arbitrary command execution.
- General-purpose RPC for every daemon.
- Automatic trust based on network proximity, topology edges, Graph membership, or a successful transport handshake.
- Unrestricted human operator access.
- A new RP13 opcode, frame field, or wire protocol.
- Making Assistance a replacement for Oscar's service supervision.
