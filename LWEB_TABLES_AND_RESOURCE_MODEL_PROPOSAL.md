# LWeb Resource Tables and Resolution Model — Proposal v0.2

**Status:** Proposed design; not normative and not yet implemented.
**Base:** `spec/lweb-resource-resolution-v0.1`
**Proposal branch:** `proposal/lweb-resource-tables-v0.2`
**Authority:** RP-13 `RFC0001-DRAFT.md` remains the sole authority for RP-13 v1 wire behavior. RP-13E remains the authority for its separately specified admission, rules, and bounded execution profile.

## 1. Purpose

This proposal describes how LWeb can organize resources and their relationships in compact local tables, so constrained nodes can resolve short references without repeatedly transmitting names, schemas, or descriptions.

The central rule is:

> A resource has a stable logical identity. Tables provide local, versioned ways to resolve that identity. Transports provide ways to move requests and data; they do not define the resource's identity.

LWeb is not a new radio mesh and does not replace IP, DNS, HTTP, MQTT, LoRaWAN, Meshtastic, or MeshCore. It is a resource and interface layer that can use adapters to reach resources through those systems.

## 2. Keep the layers separate

| Layer | Responsibility | Must not become |
|---|---|---|
| Resource identity | Stable name and RID for a logical resource | A radio address or temporary route |
| Resource tables | Local indexes, schemas, templates, atoms, manifests, and relationships | An implicit authority to execute |
| Resolver | Find an acceptable local, peer, or gateway copy | A transport-specific router |
| RP-13 | Existing compact frame/reference/state-update contract | A variable-length document protocol |
| RP-13E | Explicit admission, policy, replay, and bounded-action controls as specified by its profile | A requirement to encrypt all traffic |
| Transport adapters | Carry data over LoRa, LoRaWAN gateways, Wi-Fi/IP, USB, Ethernet, or Internet | A change to resource identity |

An application asks for a resource or capability. The resolver selects a permitted source and adapter. The receiving implementation validates the reference and applies the existing RP-13/RP-13E rules before state changes.

## 3. Identity: name, RID, CID, and local handle

These identifiers have different jobs and MUST NOT be conflated.

| Identifier | Meaning | Stability |
|---|---|---|
| Canonical name | Human-readable logical name, e.g. `lweb://venice/sensors/temperature/01` | Stable while the namespace owner keeps the name assigned |
| RID | Full digest of the canonical name, as defined in Resource Resolution v0.1 | Stable for that canonical name |
| CID | Digest of one exact immutable byte representation | Changes whenever the bytes change |
| Local handle | Small table index used by a particular node/table generation | Local and temporary; may change after table rebuild |

A 16-bit or 8-bit local handle is an optimization, not a globally unique resource identity. A frame containing a local handle is meaningful only when the receiver has the matching table ID and generation (or another explicitly scoped context). If the required table is missing or mismatched, the receiver MUST reject the reference or request a table update over a supported control/data transport. It MUST NOT guess.

The full RID/CID model in `LWEB_RESOURCE_RESOLUTION_V0_1.md` remains the logical identity model. This proposal does not redefine it.

## 4. Proposed table families

The following is a logical table model. It does not yet define binary file layouts or new RP-13 opcodes.

| Table family | Key | Stores | Typical update rate |
|---|---|---|---|
| Namespace registry | namespace ID / authority | Namespace ownership rules, canonicalization rules, allowed publishers | Rare |
| Resource directory | RID | Resource name, type, schema, current manifest reference, policy class | Occasional |
| Manifest index | RID + publisher + revision | CID, size, media type, schema version, expiry, provenance | Occasional |
| Object/content index | CID | Local storage location, byte length, verification state | On content arrival |
| Schema/template registry | schema or template ID + version | Field definitions, slot definitions, allowed operations, compatibility | Rare |
| Atom dictionary | dictionary ID + version + atom ID | Compact token to locally installed meaning/value | Rare |
| Anchor/spatial table | anchor-table ID + version + index | Geographic or other pre-agreed reference points | Rare or scheduled |
| Reverse dependency index | dependency RID/CID | Resources/templates that depend on an item | Derived |
| Locator/peer table | RID/CID + source | Candidate local peer, gateway, interface, lease expiry | Dynamic |
| Cache/lease table | RID/CID + local scope | Freshness, pinning, retention, stale/current status | Dynamic |
| Policy table | subject + resource + operation | Read/write/execute/advertise/relay permissions and limits | Controlled |
| Audit/event table | local sequence | Requests, decisions, state changes, failures, source and time quality | Append-oriented |

### 4.1 Static versus dynamic tables

**Mostly static / provisioned tables**
- namespace registry;
- schema/template registry;
- atom dictionaries;
- anchor tables;
- installed policy definitions.

These should change infrequently and be distributed as versioned bundles. A constrained node should not need to download them during every interaction.

**Dynamic tables**
- resource directory entries;
- manifest revisions;
- locators and peer observations;
- cache state and leases;
- audit events.

Dynamic tables should be bounded and independently refreshable. A node must be able to discard expired locator hints without losing the stable resource identity or installed schema.

### 4.2 Table bundle header

A future bundle format SHOULD include at least:

| Field | Purpose |
|---|---|
| `format_id` | Identifies the table family and encoding |
| `format_version` | Parser compatibility |
| `table_id` | Stable identity of the logical table |
| `generation` | Monotonic generation within the table authority |
| `entry_count` | Bounds iteration and allocation |
| `payload_length` | Bounds input before parsing |
| `payload_digest` | Detects accidental or deliberate byte changes relative to an expected digest |
| `namespace/scope` | Defines where local handles are meaningful |

The final encoding, digest algorithm agility, canonical serialization, and optional publisher authentication must be specified separately. A CRC can detect accidental corruption but is not proof of authenticity. Do not invent offsets or packed layouts until the schema and test vectors are agreed.

## 5. How a reference resolves

Example request:

`lweb://venice/sensors/temperature/01`

1. Canonicalize the name using the namespace's declared rules.
2. Compute the full RID.
3. Look up the RID in the local resource directory.
4. Read the current manifest index entry and check its revision, schema, expiry, policy, and expected CID.
5. Check the local object/content index for that CID.
6. If present, verify the bytes against the CID and return the local object with provenance and freshness status.
7. If absent, consult unexpired locator/peer entries that policy permits.
8. Query a bounded set of peers using an available adapter; verify the returned manifest and bytes.
9. If peer resolution fails and policy allows it, consult a configured gateway.
10. Return an explicit result: local-current, local-stale, peer-verified, gateway-verified, not-found, offline, expired, unauthorized, hash-mismatch, unsupported-schema, or limit-reached.

A locator is only a hint. It does not prove that a source has the resource or is authorized to publish it.

## 6. Example: what is sent versus what is stored locally

Assume two nodes have already installed the same table bundle:

- table ID: `venice-sensors`
- generation: `7`
- local handle: `0x002A` means the temperature resource in that exact table generation.

A compact application reference may carry the scoped handle where an existing profile has a suitable field for it. The receiving side resolves `(table_id, generation, 0x002A)` to the full RID and schema locally.

The sender does not need to transmit the complete resource name and schema on every update.

Important constraints:

- This is a conceptual example, not a new RP-13 frame layout.
- Existing RP-13 fields and opcode meanings MUST NOT be repurposed to carry a generic resource handle.
- `0x11 TABLE_PTR` retains its existing geographic-anchor meaning in the current RFC.
- If the current wire profile has no field for a scoped resource handle, use a local API or a separately specified future profile. Do not overload an existing field.
- A table mismatch must fail closed with a typed error; never silently resolve an index against a different generation.

## 7. Table installation, updates, and rollback

Table updates must be atomic from the receiver's perspective:

1. Receive a candidate bundle into a bounded staging area.
2. Check format ID/version, declared length, entry count, scope, and digest.
3. Parse and validate every entry, including duplicate keys and cross-table references.
4. Check schema compatibility and local policy.
5. Build or validate dependent indexes.
6. Commit the new generation atomically.
7. Retain the previous known-good generation until the new generation passes local validation and any required conformance checks.
8. Record the installation result in the audit/event table.

Never partially apply a table bundle. A receiver must not mix entries from two generations unless a future format explicitly defines that behavior.

Rollback restores a previously validated generation; it does not roll back independent audit history. Generation rollback or publisher rollback must be visible as an explicit policy event.

## 8. Reverse pointers and reverse indexes

Reverse pointers should reduce repeated payload, not create hidden global addresses.

Two different concepts must remain separate:

1. **Wire/local reverse pointer:** a compact index into a receiver-held table, scoped by a table ID and generation.
2. **Reverse dependency index:** a derived lookup from a dependency to resources or templates that depend on it.

The reverse dependency index is rebuildable and is never authoritative. It helps the resolver find affected resources after a schema, atom, or content update.

A dependency graph must enforce maximum depth, fan-out, byte count, and cycle detection. A cycle is reported, not recursively followed forever.

## 9. Transport independence

The resolver core MUST NOT contain LoRa-specific, Wi-Fi-specific, USB-specific, or HTTP-specific addressing logic.

Each adapter implements a small common contract:

- advertise or discover a candidate resource/source;
- request a manifest or bounded object;
- return received bytes plus source/provenance metadata;
- report timeout, unavailable, unsupported, or transport failure;
- enforce transport-specific size, retry, rate, and airtime limits.

Possible adapters:

| Adapter | Role |
|---|---|
| Local memory/filesystem | Installed tables and cached objects |
| USB/serial | Direct phone/device provisioning and transfer |
| Wi-Fi/Ethernet | LAN peer discovery and object transfer |
| LoRa | Small announcements or explicitly specified compact references; not assumed to carry arbitrary manifests |
| LoRaWAN | Gateway/network-server integration, not peer mesh behavior |
| Meshtastic | Adapter to its supported node/message interfaces |
| MeshCore | Separate adapter to its supported companion/repeater interfaces |
| Internet/IP gateway | HTTP, DNS, MQTT, CoAP, and other upstream integrations |

Meshtastic and MeshCore remain distinct systems. LWeb adapters translate their exposed capabilities; LWeb does not make their radio packets wire-compatible.

## 10. Open communication, auditing, and optional protection

The LWeb default profile is open and inspectable: ordinary protocol metadata and ordinary resource payloads are plaintext unless a resource policy explicitly selects a protected envelope.

No encryption layer is added merely to make a table or reference work. The protocol must remain useful on constrained devices without mandatory key exchange or encryption overhead.

However, visibility is not proof of origin or integrity:

- Plaintext means content can be read.
- A digest can verify that bytes match an expected CID, but does not identify who published them.
- A CRC detects accidental corruption, not malicious modification.
- Authentication, authorization, replay protection, and confidentiality are separate controls.
- RP-13 v1 remains plaintext and unauthenticated as documented; this proposal does not change that fact.
- RP-13E policy/admission checks remain separate from payload confidentiality.
- An optional protected envelope may be used for selected SOS or sensitive resources. It must be explicit, independently versioned, bounded, and removable from the ordinary path.

Audit records SHOULD be readable and exportable in a documented format. They SHOULD record operation, resource RID, actor/source attribution available to the receiver, decision, result, table generation, timestamp, and clock-quality status.

An ordinary plaintext local audit log is inspectable but is not tamper-proof. If a deployment needs independently verifiable audit evidence, it can add optional signed checkpoints or externally witnessed digests. Such evidence must not be represented as available in the base open profile.

Never log credentials, private keys, or sensitive payloads merely to make auditing more complete.

## 11. Bounded-resource requirements

Every table and resolver operation must have explicit resource ceilings:

- maximum bundle bytes;
- maximum entry count;
- maximum name and schema lengths;
- maximum dependency depth and fan-out;
- maximum peer count and concurrent lookups;
- maximum request deadline and retries;
- maximum cached bytes per namespace and globally;
- maximum audit storage and retention policy.

Embedded receivers SHOULD use fixed-size buffers and preallocated indexes where practical. The implementation must report its actual memory cost on each target; do not claim zero-heap or constant-time behavior without measurement.

Large objects should be transferred over a suitable high-bandwidth adapter. LoRa should carry compact announcements/references and small state changes, not be treated as a universal bulk transport.

## 12. Relationship to existing repository work

This proposal builds on, but does not silently replace, existing work:

- `LWEB_RESOURCE_RESOLUTION_V0_1.md`: canonical names, RID/CID, manifests, local-first resolution, cache and gateway behavior.
- `ARCHITECTURE.md`: three-tier separation and local expansion model.
- `PROJECT_PHILOSOPHY.md`: fixed-frame, reverse-pointer, local-first, plaintext-v1 principles.
- `LWEB13_GATEWAY_TRANSLATOR.md` and `lweb13_gateway.py`: gateway-side route mapping and bounded patch translation.
- RP-13E `docs/TABLE-DEMO-FIXTURE-V1.md` and `tools/show_tables.py`: existing provisional table-generation demo; its JSON-encoded `tables.bin` is a fixture, not a final normative binary format.
- RP-13E registry and vector work: separate authority and conformance assets.

Do not duplicate or redefine the RP-13E table-demo format here. Instead, use it as an implementation experiment and compare it against the logical table families above before choosing a stable bundle format.

## 13. Proposed repository layout

The following is a suggested future organization, not a claim that these files already exist:

```text
lweb/
  README.md
  docs/
    ETHOS.md
    RESOURCE_MODEL.md
    TABLES_AND_INDEXES.md
    RESOLUTION.md
    ADAPTER_CONTRACT.md
    AUDIT_AND_SECURITY.md
    INTEROPERABILITY.md
  schemas/
    namespace.schema.json
    resource-manifest.schema.json
    table-bundle.schema.json
  examples/
    venice-sensors/
  test-vectors/
    names.json
    manifests.json
    table-bundles.json
```

The RP-13 and RP-13E repositories remain the implementation/specification homes for their respective protocol layers. LWeb owns the cross-transport resource model and adapter contract.

## 14. Proposed implementation sequence

**P0 — Document and freeze vocabulary**
- Agree on resource, RID, CID, local handle, table ID, generation, manifest, locator, and adapter.
- Keep the RP-13 13-byte wire contract unchanged.

**P1 — Local resolver and logical tables**
- Implement canonical-name and RID/CID helpers.
- Implement in-memory namespace/resource/manifest/schema/atom tables.
- Add local object store and typed resolution results.
- Test missing table, wrong generation, unknown handle, stale manifest, and hash mismatch.

**P2 — Bundle builder/validator**
- Generate deterministic table bundles.
- Validate into staging and commit atomically.
- Add golden vectors and memory/size reports for Python, JavaScript, and C/ESP32 targets.

**P3 — LAN/USB adapters**
- Add one LAN adapter and one USB/serial adapter using the same resolver API.
- Test identical resource identity across both transports.

**P4 — Mesh and gateway adapters**
- Add separate Meshtastic, MeshCore, and LoRaWAN gateway adapters based on their supported interfaces.
- Bound discovery and airtime; do not add arbitrary fragmentation to RP-13 v1.

**P5 — Optional protected resource envelope**
- Specify only after the open profile works.
- Keep SOS/sensitive-resource protection explicit and separate from ordinary table lookup.

## 15. Questions that must be answered before a normative v0.2

1. Which tables are mandatory for the smallest useful node, and which are optional?
2. What is the minimum table-generation width and wrap/rollover policy?
3. Which authority assigns namespace IDs and table IDs in a community deployment?
4. How are table bundles synchronized when nodes are offline for long periods?
5. How are conflicting publishers and revisions handled?
6. Which tables must be replicated to every node, and which remain gateway-local?
7. What is the smallest useful resource-handle width for RP-13E application profiles?
8. How do we recover when a receiver has a valid but old table generation?
9. What audit fields are essential without storing sensitive payloads?
10. Which adapter is the first interoperability target: USB, Wi-Fi LAN, Meshtastic, MeshCore, or LoRaWAN gateway?

## 16. Status and non-claims

This document is a proposal only. It adds no code, no new wire opcode, no new RP-13 frame layout, and no new RP-13E rule.

It does not claim that cross-network resource discovery, table synchronization, or adapters are implemented or tested.

Acceptance requires:
- review against the current RP-13 and RP-13E specifications;
- agreement on the logical table model;
- deterministic schemas and golden vectors;
- local resolver tests;
- measured memory/storage costs on target hardware;
- cross-runtime conformance;
- independent adapter interoperability tests.

**Design principle:** Store shared meaning once, reference it compactly, resolve it locally, move only what changed, and make every authority decision inspectable.
