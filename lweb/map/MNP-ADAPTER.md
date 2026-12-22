# MNP v1 semantic adapter

Status: implemented as a first-class semantic import adapter in the shared LWeb topology runtime. The RP13 wire packet can carry one trailing MNP bridge byte: the original 13-byte RP13 frame is unchanged and the MNP byte is byte 13 (14 bytes total). This semantic adapter remains the full topology-record import path; the bridge byte is only compact verb/polarity/context metadata.

## Contract

A bundle uses `schema: "lweb.mnp/1"` and `version: 1`, with optional `nodes`, `links`, and `observations` arrays. Node and link identifiers are source-local and namespaced as `mnp:{id}` and `mnp-link:{id}`; observation IDs use `mnp-observation:{id}`. Timestamps ending in `_ms` are Unix milliseconds. Coordinates are decimal latitude/longitude. Round-trip time is milliseconds. Reliability is a 0..1 scalar.

Links are directed unless `directed: false` is explicitly supplied. A geographic coordinate or nearby node never creates a link. Missing evidence defaults to `declared`; missing membership defaults to `unknown`.

## Admission and partial acceptance

- Wrong root schema/version is a source-level soft rejection; existing topology remains intact.
- Malformed individual records are skipped with bounded diagnostics; valid records in the same bundle still import.
- Per-bundle limits: 10,000 nodes, 20,000 links, 20,000 observations.
- Duplicate node IDs, unknown link endpoints, unknown observation subjects, invalid coordinates and implausible future timestamps are reported.
- All imported records remain `authorization: not-authorized`.
- Because this v1 semantic boundary does not authenticate its publisher, claimed `member`/`gateway` membership is shown as `candidate`; claimed round trips and observed link timestamps are preserved as metadata, not promoted into live reachability or routable edges. MNP relationships are discovery-only until independently verified.
- MNP trust is labeled `mnp-reported`; no claim becomes a verified RP13 peer or relay permission.
- The adapter performs no RP13 byte parsing, opcode translation, radio transmission, or key handling.

## Runtime

JavaScript: `LWebMapEngine.importMNP(bundle)` normalizes records through `fromMNP` and imports them into the same MapStore, MapIndex, topology graph, and route selector used by RP13, CMOM, and R-LINK.

Python: `LWebMapRuntime.import_mnp(bundle)` projects the same versioned semantic records into the host topology snapshot. Both implementations report accepted counts and diagnostics.

## Known limitations

This v1 adapter is a normalized semantic interchange boundary. The one-byte RP13 MNP bridge does not encode full node/link/observation records; it carries only the compact MNP verb, polarity, and context fields. A complete MNP record transport, authenticated publisher identity, signatures, replay protection, schema negotiation, delta synchronization, deletion/tombstone semantics, and conflict resolution for repeated updates remain separate work. Re-importing an ID updates that namespaced record; omission from a later bundle does not delete it. These are incremental protocol lifecycle capabilities, not reasons to stop valid local topology imports.

## Interoperability gate

Use shared JSON fixtures to assert equivalent JavaScript/Python node, link, observation, partial-acceptance, and authorization semantics. A future MNP transport can deliver this bundle without changing the shared topology contract.
