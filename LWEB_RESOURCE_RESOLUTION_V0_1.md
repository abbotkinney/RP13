# LWeb Resource Resolution Specification v0.1

**Status:** Experimental architecture specification  
**Target repository:** RP-13  
**Source branch (historical):** `spec/lweb-resource-resolution-v0.1`  
**Authority:** This document is subordinate to `RFC0001-DRAFT.md`. It does not amend the RP-13 v1 wire contract.

## 1. Purpose

This specification defines a transport-neutral model for naming, identifying, resolving, validating, caching, and retrieving LWeb resources.

LWeb is local-first. A node MUST attempt to satisfy a resource reference from its own installed or cached resources before asking another node or an upstream gateway. A resource name identifies *what* is requested; a content digest identifies *which exact bytes* are acceptable; a locator describes *where a copy may currently be found*. These are separate concepts.

The resolver is an application/service layer. It is not a replacement for DNS, IP, routing, or HTTP. It may use those systems at a gateway or on capable local transports.

## 2. Scope and non-goals

This version specifies:

- resource naming and stable logical identity;
- immutable content identity and manifest metadata;
- compatibility and version checks;
- local-first lookup and bounded peer discovery;
- cache validation, leases, invalidation, and eviction;
- gateway fallback and offline behavior;
- trust, authorization, privacy, and resource limits;
- conformance requirements and a staged implementation plan.

This version does NOT specify:

- a new RP-13 opcode or a change to any existing opcode;
- a replacement for the fixed 13-octet RP-13 v1 frame;
- a new RP-13E authenticated envelope or key-management scheme;
- a final binary encoding for manifests, indexes, or cache records;
- a global DHT, mandatory peer topology, or global public naming authority;
- arbitrary remote code, HTML, JavaScript, or executable template transfer;
- reliable delivery over LoRa or any transport that does not already provide it.

## 3. Normative language and authority

The terms MUST, MUST NOT, SHOULD, SHOULD NOT, and MAY are normative.

`RFC0001-DRAFT.md` remains the sole normative source for RP-13 v1 frame structure, opcode semantics, admission gates, leases, and conformance vectors. If this document conflicts with that RFC, the RFC wins.

The resource resolver MUST NOT reinterpret existing RP-13 fields or repurpose an opcode. In particular:

- `0x11 TABLE_PTR` remains a geographic anchor pointer.
- `0x20 WEB_OPEN` remains a local page/template advertisement with a short route key.
- `0x21 WEB_PATCH`, `0x22 WEB_ACTION`, and `0x23 WEB_PATCH_EX` retain their existing meanings and bounds.
- The v1 frame remains exactly 13 octets.
- RP-13 v1 remains plaintext and unauthenticated; resource resolution MUST NOT imply otherwise.

Any future on-wire resource query, manifest exchange, or content-transfer profile requires a separately versioned specification and conformance vectors. Until then, resource resolution may be implemented through local APIs, an explicitly configured IP/USB/Wi-Fi control channel, or pre-provisioned local data. A LoRa node MUST NOT assume that a full manifest or object can be fetched through an existing 13-byte frame.

## 4. Resource model

A resource has four distinct identifiers or descriptors:

1. **Resource name:** human/operator-facing name in a namespace.
2. **Resource ID (RID):** stable logical identity derived from the canonical name.
3. **Content ID (CID):** digest of one exact immutable representation.
4. **Locator:** transient hint describing a possible source (local cache, peer, or gateway).

A locator is not identity and MUST NOT be treated as proof that the resource exists or is trustworthy.

### 4.1 Canonical resource names

The proposed textual form is:

`lweb://<authority>/<path>`

Examples:

- `lweb://venice/surf/report`
- `lweb://venice/geo/cache/014`
- `lweb://community/events/boardwalk`

This URI form is a logical name, not a URL that necessarily resolves through DNS or HTTP.

For RID derivation, implementations MUST:

1. parse the scheme as the literal ASCII string `lweb`;
2. require a non-empty authority and path;
3. normalize Unicode strings to NFC;
4. lowercase the ASCII scheme and authority;
5. preserve path case unless the namespace explicitly declares case-insensitive paths;
6. reject control characters, NUL, empty path segments, dot segments (`.` and `..`), and percent-encoded ambiguity;
7. encode the canonical name as UTF-8.

Namespace-specific case rules MUST be declared in the namespace registry. Implementations MUST NOT silently apply filesystem-specific path normalization.

### 4.2 Resource ID derivation

For this experimental profile:

`RID = SHA-256(UTF8(canonical_name))`

RID is the full 32-byte digest. Truncation is not permitted in the v0.1 logical model. A future compact wire profile MAY carry a shorter handle only when it is explicitly scoped to a verified manifest/table version and collision handling is specified.

A name-to-RID mapping is deterministic. A namespace owner controls publication authority, not the mathematical derivation of the RID.

### 4.3 Content ID

For a complete immutable representation:

`CID = SHA-256(resource_bytes)`

The digest is calculated over the exact byte sequence, before any transport framing. A representation's media type, schema, or compression metadata does not alter the digest input. If bytes change, CID changes.

SHA-256 is selected for the v0.1 reference profile. Algorithm agility must be represented in metadata before another digest algorithm is introduced. CRC-32 MAY be used for accidental corruption checks, but MUST NOT be treated as a cryptographic integrity or authenticity check.

### 4.4 Mutable names and immutable content

A logical resource name may point to a new content version over time:

`canonical name -> signed manifest -> CID -> immutable bytes`

The content addressed by a CID MUST be immutable. Updating a resource creates a new CID and a new manifest revision; it does not mutate bytes already identified by the old CID.

A client may retain an older verified version when offline, but MUST label it stale or version-pinned rather than presenting it as current.

## 5. Manifest model

A manifest binds a RID to a specific representation and its publication metadata. The following is a conceptual schema, not a final wire or binary encoding:

```json
{
  "manifest_version": 1,
  "resource_name": "lweb://venice/surf/report",
  "rid": "sha256:<64 lowercase hex characters>",
  "revision": 3,
  "content": {
    "cid": "sha256:<64 lowercase hex characters>",
    "size": 1842,
    "media_type": "application/vnd.lweb.atom-state+json",
    "schema_id": "venice.surf-report",
    "schema_version": 1
  },
  "publisher": {
    "namespace": "venice",
    "key_id": "publisher-key-01"
  },
  "issued_at": "2026-12-09T00:00:00Z",
  "expires_at": "2026-12-09T06:00:00Z",
  "dependencies": [],
  "policy": {
    "visibility": "mesh",
    "cache_class": "normal"
  },
  "signature": {
    "algorithm": "ed25519",
    "value": "<signature bytes encoded by the selected manifest format>"
  }
}
```

The example is illustrative. It does not assign real publisher keys, resource IDs, or a canonical serialization.

A manifest implementation MUST validate:

- manifest format version;
- canonical resource name and recomputed RID;
- CID algorithm and digest syntax;
- declared size against actual retrieved bytes;
- media type and schema identifier;
- schema compatibility;
- revision and timestamps;
- dependency count and depth limits;
- publisher authorization and signature when the namespace requires authenticated publication;
- local policy for visibility, caching, and gateway access.

The signature MUST cover a deterministic canonical representation of every security-relevant manifest field except the signature value itself. The final canonical serialization and signature envelope are deferred to a later manifest-format specification. Implementations MUST NOT sign ad hoc JSON serialization.

An unsigned manifest MAY be accepted only in an explicitly configured open/test namespace. The UI and APIs MUST mark it unverified. A content digest proves byte equality with the advertised CID; it does not prove publisher identity or authorization.

## 6. Schema and compatibility

Every structured resource MUST declare a schema identifier and schema version. Opaque byte resources MAY omit schema metadata only when the consuming application treats them as opaque bytes.

A consumer MUST reject a resource it cannot parse safely. It MUST NOT guess a schema from the filename, media type alone, or resource name.

Compatibility policy:

- additive optional fields: MAY be accepted when the schema explicitly permits unknown optional fields;
- missing required fields: reject;
- unknown required feature: reject with an explicit unsupported-feature result;
- incompatible major schema version: reject;
- unknown optional extension: ignore only if the schema defines it as safely ignorable.

A resource manifest version, resource revision, schema version, and content digest are distinct fields and MUST NOT be conflated.

## 7. Resolution algorithm

Resolution follows this ordered process:

1. **Parse and canonicalize.** Reject invalid names before lookup.
2. **Resolve RID.** Compute the stable logical ID.
3. **Check local registry.** Find installed namespace metadata and the current known manifest.
4. **Check local content store.** If the requested/pinned CID exists, verify its digest and size before use.
5. **Check local policy.** Confirm visibility, authorization, schema compatibility, expiry, and application permissions.
6. **Check authorized peer sources.** Only if policy allows and a supported peer-discovery transport is configured.
7. **Check configured gateway.** Only if the caller's policy permits upstream access and a gateway is available.
8. **Return a typed failure.** Do not silently substitute unrelated or unverified content.

A resolver MUST distinguish at least:

- `FOUND_LOCAL_CURRENT`
- `FOUND_LOCAL_STALE`
- `FOUND_PEER_VERIFIED`
- `FOUND_GATEWAY_VERIFIED`
- `NOT_FOUND`
- `OFFLINE`
- `EXPIRED`
- `UNAUTHORIZED`
- `UNTRUSTED_PUBLISHER`
- `HASH_MISMATCH`
- `SCHEMA_UNSUPPORTED`
- `RESOURCE_TOO_LARGE`
- `DISCOVERY_LIMIT_REACHED`

A stale local copy MAY be returned when the caller explicitly allows stale data. The result MUST expose its revision, CID, and freshness state.

## 8. Peer discovery and bounded search

Peer discovery is transport-specific and deliberately not assigned a new RP-13 opcode in v0.1.

A peer advertisement is only a locator hint. It SHOULD contain the RID or CID being advertised, an expiry, a peer/service identifier, and a transport-specific locator. It MUST NOT be treated as a publisher signature or content proof.

Every discovery operation MUST be bounded by all of:

- maximum hop count;
- maximum total peers queried;
- maximum concurrent requests;
- request deadline;
- per-peer rate limit;
- maximum manifest and content size;
- maximum retries.

Suggested conservative defaults for an initial LAN test profile (tunable deployment policy, not wire constants):

| Limit | Initial value |
|---|---:|
| Hop limit | 2 |
| Total peers queried | 8 |
| Concurrent peer requests | 3 |
| Discovery deadline | 2 seconds |
| Manifest maximum | 16 KiB |
| Resource maximum | 1 MiB |
| Per-peer outstanding requests | 2 |

A deployment MUST define its own limits for constrained transports. LoRa discovery SHOULD be announcement- or schedule-based and MUST avoid uncontrolled broadcast query floods. No node is required to serve arbitrary peer requests.

A peer response MUST be verified against the requested CID or manifest before the content is exposed to an application. A peer's assertion that it has a resource is not sufficient.

## 9. Cache behavior

### 9.1 Cache key and storage

The immutable content store is keyed by CID, not by resource name or peer locator. Multiple logical resources may reference the same CID and share one stored byte object.

The manifest store is keyed by RID plus publisher/namespace identity and revision. If multiple authorized publishers can publish under a namespace, local policy MUST define how publisher authority and competing revisions are resolved.

### 9.2 Freshness and leases

Manifest freshness is controlled by `issued_at`, `expires_at`, revision, and namespace policy. Cache retention is a separate local decision.

- An expired manifest MUST NOT be represented as current.
- Expired metadata MAY be retained for offline history, clearly marked expired.
- Immutable content MAY remain cached after its manifest expires, but it MUST NOT become newly trusted solely because the bytes remain present.
- Clock uncertainty MUST be surfaced; a device with no trustworthy clock SHOULD use monotonic age since observation and mark wall-clock validity unknown.

A cache lease controls how long a locator or advertisement is considered usable. It does not change the CID and does not extend publisher authorization.

### 9.3 Invalidation and updates

A new manifest revision changes the name-to-CID mapping. It does not require deleting the old content immediately.

Invalidation messages are optimization hints only. Correctness MUST come from validating the manifest revision, expiry, and CID. A node MUST NOT trust a peer's unauthenticated invalidation as authority to delete content.

### 9.4 Eviction

Eviction is local policy. A cache SHOULD consider size, recency, frequency, pinning, namespace priority, and storage pressure. A cache MUST NOT evict application-pinned or administratively pinned content without an explicit policy event. Eviction MUST NOT modify the meaning of a CID.

## 10. Reverse dependency index

A local reverse index MAY map a dependency CID or RID to resources/templates that depend on it:

`dependency -> dependent resource IDs`

This index is derived metadata. It MUST be rebuildable from validated manifests and MUST NOT be the authoritative source of dependency truth.

When content or a manifest changes, the resolver MAY use the reverse index to identify affected local views. It MUST revalidate the dependency graph before applying updates.

Dependency processing MUST enforce maximum depth, maximum fan-out, cycle detection, and total byte limits. Cycles MUST be reported; implementations MUST NOT recurse indefinitely.

The proposed names `objects.bin`, `reverse.bin`, and `manifest.bin` are reserved as design candidates only. This specification does not define their binary layouts, headers, CRCs, offsets, or serialization. Those formats require separate schemas and test vectors.

## 11. Gateway resolution

A gateway is an explicitly configured boundary adapter between LWeb and external systems such as DNS, HTTPS, APIs, MQTT, or other IP services.

Gateway fallback MUST be policy-controlled. A caller or namespace may prohibit upstream access, require a named gateway, or allow a configured default gateway.

A gateway MUST:

- enforce request and response size limits;
- validate destination policy and prevent access to loopback, link-local, private, or otherwise prohibited destinations unless explicitly allowlisted for the deployment;
- prevent open-proxy behavior and SSRF;
- apply upstream authentication only on the gateway side;
- strip secrets and credentials from manifests, peer advertisements, logs, and RP-13 frames;
- normalize remote data into an installed LWeb schema/template;
- identify the publisher or gateway that produced the normalized representation;
- preserve source provenance and retrieval time;
- never forward arbitrary remote HTML or executable JavaScript for execution by a constrained LWeb receiver.

A gateway's HTTPS connection does not encrypt or authenticate plaintext RP-13 radio frames. RP-13E or another separately specified secure transport profile is required where authenticated mesh transport is needed.

## 12. Privacy and security

Resource names, locators, and cache queries can reveal user interests, locations, and social relationships. Implementations SHOULD minimize query disclosure, avoid broadcasting full human-readable names when a scoped identifier suffices, and provide namespace-level visibility controls.

Implementations MUST:

- verify content digest before use;
- validate manifest structure before allocation or parsing;
- cap lengths, dependency depth, peer fan-out, and parsing work;
- treat peer advertisements and received metadata as untrusted input;
- separate publisher authentication from content integrity;
- enforce namespace and application authorization;
- avoid executing fetched content;
- avoid exposing private resources through shared caches;
- avoid logging secrets, precise location, or private resource names unnecessarily.

RP-13 v1 has no cryptographic authentication, confidentiality, or replay protection. No security property in this document upgrades that wire profile. Where authenticated publisher identity is required, the manifest signature must be checked against a locally trusted namespace policy. Where authenticated peer transport is required, use a separately specified and validated secure profile.

## 13. API boundary (conceptual)

A runtime implementation SHOULD expose a transport-neutral resolver API similar to:

```text
resolve(name, policy) -> ResolveResult
get_by_cid(cid, policy) -> VerifiedObject
publish_manifest(manifest, policy) -> PublishResult
advertise(locator, lease, policy) -> AdvertisementResult
invalidate_hint(rid, revision) -> HintResult
```

These are conceptual operation names, not a required programming-language API or network endpoint set.

The resolver API MUST return explicit provenance, verification state, revision, CID, freshness, and failure reason. Callers MUST be able to prohibit peer discovery and gateway fallback.

## 14. Reference flow: Venice surf report

1. The device requests `lweb://venice/surf/report`.
2. It canonicalizes the name and computes RID.
3. It finds a locally cached manifest.
4. It checks manifest expiry, publisher policy, schema compatibility, and the CID.
5. If the current content bytes are cached, it recomputes SHA-256 and serves them locally.
6. If not cached, it asks only peers permitted by local policy, with bounded fan-out and deadline.
7. A responding peer supplies bytes and manifest; the receiver verifies the digest and publisher policy.
8. If no peer can satisfy the request and gateway access is permitted, the configured gateway fetches/normalizes the upstream data and publishes a new manifest.
9. If all sources fail, the application receives an explicit offline/not-found result and may display a previously verified stale version if the user policy allows it.

The radio edge is not assumed to transport the manifest or full report in this flow. A future compact announcement profile may advertise a scoped RID/CID handle, but that is outside this specification.

## 15. Conformance requirements

An implementation claiming v0.1 resolver conformance MUST test at least:

1. canonical name normalization and invalid-name rejection;
2. deterministic RID derivation;
3. CID verification and hash mismatch rejection;
4. manifest size, timestamp, signature-policy, and schema validation;
5. local cache hit and local stale result;
6. duplicate content shared by multiple logical names;
7. bounded peer search, timeout, fan-out, and retry behavior;
8. peer locator expiry;
9. gateway disabled, unavailable, and prohibited-destination cases;
10. dependency cycle, depth, and fan-out limits;
11. offline operation with a verified cached object;
12. explicit provenance and typed failure results;
13. confirmation that no existing RP-13 frame bytes, opcode assignments, or RFC vectors changed.

A passing unit test does not prove multi-vendor interoperability, radio performance, cryptographic key governance, or production security.

## 16. Implementation phases

### Phase A — Local-only reference
Implement canonical names, RID/CID helpers, manifest model, validation, local content store, and typed resolver results. No network discovery.

### Phase B — LAN peer adapter
Add bounded peer advertisement and retrieval over a configured LAN transport. Verify every manifest and content digest. Keep discovery adapter separate from resolver core.

### Phase C — Gateway adapter
Add policy-controlled upstream resolution and normalization. Include destination allowlists, SSRF defenses, provenance, and bounded response handling.

### Phase D — Constrained transport profile
Only after A-C are tested, define a separate compact announcement/request profile for constrained transports. It must specify exact encoding, compatibility, authorization, fragmentation or no-fragmentation behavior, airtime limits, and conformance vectors. It MUST NOT silently change RFC0001 v1.

### Phase E — Optional binary indexes
Only after the logical schema stabilizes, specify binary `objects.bin`, `reverse.bin`, and manifest storage formats with explicit endianness, field widths, versioning, bounds, integrity checks, migration rules, and golden vectors.

## 17. Open decisions for v0.2

The following are intentionally unresolved and MUST be settled before interoperable binary or wire formats are published:

- deterministic manifest serialization and signature envelope;
- namespace ownership, delegation, revocation, and key rotation;
- publisher conflict resolution for shared namespaces;
- peer discovery protocol per transport;
- resource chunking/resume for large objects;
- storage quotas and replication policy;
- exact stale-serving policy for time-sensitive data;
- whether a future compact profile uses a full CID, scoped short handle, or manifest table index.

## 18. References and design context

This design is informed by established separation between resource names, resource identifiers, peers, and storage locations in IETF RELOAD (RFC 6940), and by its separate service-discovery usage (RFC 7374). LWeb does not adopt RELOAD's wire protocol or overlay topology; these references are architectural context only.

- RFC 6940: https://www.rfc-editor.org/rfc/rfc6940
- RFC 7374: https://www.rfc-editor.org/rfc/rfc7374

---

**Change control:** This document is an experimental LWeb application-layer specification. It does not supersede `RFC0001-DRAFT.md`, does not modify `vectors.json`, and does not define RP-13E behavior.
