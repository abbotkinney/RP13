# LWeb Resource Library v1

## Purpose

The Resource Library is the durable local storage subsystem for the existing
LWeb Resource Engine. It is designed for machines: bounded, deterministic,
content-addressed, inspectable, and usable without a network connection.

The Resource Engine remains the authority for names, namespace policy,
publisher verification, revision rules, schema admission, dependencies and
resolution. The Library supplies durable bytes and a persistent manifest
catalog. It does not decide who is trusted and it does not communicate with
other machines.

## Architecture

- Resource Engine: policy, admission, resolution and semantic resource model.
- Resource Library: SQLite manifest/dependency catalog plus immutable object
  files addressed by SHA-256 CID.
- Transport adapters: Reticulum, CDF, USB, UDP, Wi-Fi and future transports
  move complete resource objects; they do not become storage authorities.
- Faction host: configures its own namespace verifiers and schemas, opens its
  own library, and decides which resources can be exported or replicated.

A resource name has a stable RID. Each revision points to a content CID.
Different names or revisions with identical bytes share one physical object.
Old manifests remain available as history; resolution continues to select the
highest admitted revision under existing Resource Engine rules.

## Storage layout

```
lweb-library/
  library.sqlite3
  library.sqlite3-wal
  library.sqlite3-shm
  objects/
    sha256/
      ab/
        cdef...       # remaining CID characters
```

SQLite stores object sizes, immutable manifests, signatures and normalized
dependency edges. Object files contain the original bytes unchanged. There is
no compression or encryption in this layer: the CID always describes the
exact resource bytes. Filesystem encryption may be supplied by the host when
required; it is not silently imposed on small machines.

SQLite uses WAL, foreign keys, a 30-second busy timeout and FULL synchronous
commits. Object files are written to a temporary file, flushed, fsynced and
atomically renamed before the manifest transaction commits. A crash can leave
an unreferenced object file, but cannot publish a manifest for a partial file.

## Machine contract

`LWebResourceLibrary(root, max_total_bytes=...)` provides:

- `load_manifests()`: restore metadata without loading every object into RAM.
- `commit_resource(manifest, body)`: atomically commit a verified body and
  immutable manifest revision.
- `get_object(cid)`: read and verify exact bytes by CID.
- `stats()`: machine-readable capacity and catalog counts.
- `integrity_check()`: SQLite and object integrity report.
- `close()`: close the local database cleanly.

Pass it to the existing engine:

```python
from lweb_resource_engine import LWebResourceEngine
from lweb_resource_library import LWebResourceLibrary

library = LWebResourceLibrary("./venice-library", max_total_bytes=8 * 1024**3)
resources = LWebResourceEngine(library=library)
resources.register_namespace("venice", verifier=verify_venice_manifest)
resources.register_schema("venice.fax", 1)
```

The engine API remains the same for publishing and resolving. Without the
`library=` argument, the existing in-memory behavior is unchanged. With a
library, object bytes are not retained in the engine's in-memory object
dictionary; they are loaded on demand.

## Trust and safety boundaries

- The Library does not authenticate publishers, peers, factions or devices.
- The Engine re-applies namespace signature verification on every resolution.
  Namespace verifier functions and installed schemas are host configuration
  and must be registered again at startup.
- A Reticulum identity, RP13 node ID, CDF source ID and resource publisher ID
  remain distinct identities. A transport identity never becomes publisher
  authority by itself.
- Resource names and manifests remain governed by the existing Engine.
- The Library is local storage, not a network share and not a federation
  protocol.
- No new RP13 opcode, RP13 frame, CDF packet field or Reticulum wire metadata
  change is introduced.
- Stored content is plaintext at the application layer. Protect the host
  filesystem if its threat model requires at-rest encryption.

## Future integration points

The v1 interface intentionally leaves clean seams for later machine systems:

1. Reticulum and CDF can fetch complete objects and hand them to the Resource
   Engine for normal admission; they do not write directly into SQLite.
2. A faction replication worker can compare manifest inventories and request
   missing CIDs without changing resource names or wire protocols.
3. A schema/codec registry can interpret content by media type and
   schema_id/schema_version without embedding decoders in the storage layer.
4. A machine capability catalog can advertise storage capacity, supported
   schemas, codecs and transport paths as ordinary LWeb resources.
5. Topology can report resource availability and freshness from explicit
   receipts; the Library itself does not infer network reachability.
6. A future index can add full-text or domain-specific search while keeping
   the CID object store and manifest contract stable.

## Limits of v1

- One library instance is intended per host process.
- SQLite is the local catalog; this is not a multi-writer shared database.
- Object bodies are read into memory when resolved. The Library avoids
  retaining all objects in RAM but does not yet expose streaming reads.
- No automatic eviction, garbage collection, replication, conflict resolution,
  remote fetch, encryption, thumbnails or full-text search is implemented.
- Old revisions are retained. Capacity is bounded by `max_total_bytes`;
  when full, new unique content fails closed rather than deleting history.
- A failed database transaction may leave an unreferenced object file. This
  does not make a resource visible; orphan cleanup is a future maintenance
  operation.

## Verification

Run:

```sh
python -m unittest discover -s tests -p 'test_lweb_resource_engine.py' -v
python -m unittest discover -s tests -p 'test_lweb_resource_library.py' -v
python -m unittest discover -s tests -p 'test_lweb_reticulum_adapter.py' -v
```
