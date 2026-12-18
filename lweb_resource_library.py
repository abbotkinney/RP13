"""Persistent, content-addressed storage for the LWeb Resource Engine.

The library stores immutable resource bodies as SHA-256-addressed files and
stores versioned manifests/dependency edges in SQLite. It is local storage:
it does not perform network I/O, transport framing, identity admission, or
publisher authorization. LWebResourceEngine remains responsible for policy.
"""
from __future__ import annotations

import hashlib
import os
import re
import sqlite3
import tempfile
import threading
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from lweb_resource_engine import ResourceManifest

_HEX64 = re.compile(r"[0-9a-f]{64}\Z")
_SCHEMA_VERSION = 1


class ResourceLibraryError(RuntimeError):
    """Persistent resource storage failed or contained invalid data."""


class LWebResourceLibrary:
    """SQLite catalog + immutable SHA-256 object store.

    The root directory is owned by this library. Object bytes are written
    atomically before their manifest transaction commits. A failed transaction
    may leave an unreferenced object file, but can never publish a manifest
    pointing at a partially written object.

    One library instance is intended per host process. SQLite WAL permits
    concurrent readers and serializes writers; the instance lock protects its
    shared connection. No third-party Python package is required.
    """

    def __init__(self, root: str | os.PathLike[str], *,
                 max_total_bytes: int = 4 * 1024 * 1024 * 1024):
        if isinstance(max_total_bytes, bool) or not isinstance(max_total_bytes, int) or max_total_bytes < 1:
            raise ValueError("max_total_bytes must be a positive integer")
        self.root = Path(root).expanduser().resolve()
        self.object_root = self.root / "objects" / "sha256"
        self.object_root.mkdir(parents=True, exist_ok=True)
        self.root.mkdir(parents=True, exist_ok=True)
        self.database_path = self.root / "library.sqlite3"
        self.max_total_bytes = max_total_bytes
        self._lock = threading.RLock()
        try:
            self._db = sqlite3.connect(
                str(self.database_path), timeout=30.0,
                isolation_level=None, check_same_thread=False,
            )
            self._db.execute("PRAGMA foreign_keys=ON")
            self._db.execute("PRAGMA journal_mode=WAL")
            self._db.execute("PRAGMA synchronous=FULL")
            self._db.execute("PRAGMA busy_timeout=30000")
            self._initialize_schema()
        except Exception as exc:
            raise ResourceLibraryError(f"could not open resource library: {exc}") from exc

    def _initialize_schema(self) -> None:
        version = int(self._db.execute("PRAGMA user_version").fetchone()[0])
        if version > _SCHEMA_VERSION:
            raise ResourceLibraryError(
                f"library schema {version} is newer than supported {_SCHEMA_VERSION}"
            )
        if version == 0:
            self._db.executescript("""
                BEGIN IMMEDIATE;
                CREATE TABLE objects (
                    cid TEXT PRIMARY KEY,
                    size INTEGER NOT NULL CHECK(size >= 0)
                );
                CREATE TABLE manifests (
                    rid TEXT NOT NULL,
                    revision INTEGER NOT NULL CHECK(revision > 0),
                    canonical_name TEXT NOT NULL,
                    cid TEXT NOT NULL REFERENCES objects(cid),
                    size INTEGER NOT NULL CHECK(size >= 0),
                    media_type TEXT NOT NULL,
                    schema_id TEXT,
                    schema_version INTEGER,
                    issued_at INTEGER NOT NULL CHECK(issued_at >= 0),
                    expires_at INTEGER,
                    publisher TEXT NOT NULL,
                    signature BLOB,
                    PRIMARY KEY(rid, revision)
                );
                CREATE INDEX manifests_name_revision
                    ON manifests(canonical_name, revision DESC);
                CREATE TABLE dependencies (
                    rid TEXT NOT NULL,
                    revision INTEGER NOT NULL,
                    dependency_rid TEXT NOT NULL,
                    PRIMARY KEY(rid, revision, dependency_rid),
                    FOREIGN KEY(rid, revision)
                        REFERENCES manifests(rid, revision) ON DELETE CASCADE
                );
                CREATE INDEX dependencies_reverse
                    ON dependencies(dependency_rid);
                PRAGMA user_version=1;
                COMMIT;
            """)
        elif version != _SCHEMA_VERSION:
            raise ResourceLibraryError(f"unsupported library schema version: {version}")

    def _object_path(self, cid: str) -> Path:
        if not isinstance(cid, str) or not _HEX64.fullmatch(cid):
            raise ResourceLibraryError("object CID must be lowercase SHA-256")
        directory = self.object_root / cid[:2]
        return directory / cid[2:]

    def _write_object(self, cid: str, body: bytes) -> None:
        path = self._object_path(cid)
        path.parent.mkdir(parents=True, exist_ok=True)
        if path.exists():
            existing = path.read_bytes()
            if len(existing) != len(body) or hashlib.sha256(existing).hexdigest() != cid:
                raise ResourceLibraryError("existing content-addressed object failed integrity check")
            return
        temporary_path = None
        try:
            with tempfile.NamedTemporaryFile(
                mode="wb", dir=path.parent, prefix=".lweb-", delete=False
            ) as temporary:
                temporary_path = Path(temporary.name)
                temporary.write(body)
                temporary.flush()
                os.fsync(temporary.fileno())
            if hashlib.sha256(temporary_path.read_bytes()).hexdigest() != cid:
                raise ResourceLibraryError("object changed while being written")
            os.replace(temporary_path, path)
            try:
                directory_fd = os.open(path.parent, os.O_RDONLY)
                try:
                    os.fsync(directory_fd)
                finally:
                    os.close(directory_fd)
            except OSError:
                # Some filesystems do not support directory fsync.
                pass
        finally:
            if temporary_path is not None and temporary_path.exists():
                temporary_path.unlink()

    def commit_resource(self, manifest: ResourceManifest, body: bytes) -> None:
        """Durably store one verified body and its immutable manifest revision."""
        raw = bytes(body)
        cid = hashlib.sha256(raw).hexdigest()
        if cid != manifest.cid or len(raw) != manifest.size:
            raise ResourceLibraryError("manifest CID/size does not match resource body")
        self._write_object(cid, raw)
        with self._lock:
            try:
                self._db.execute("BEGIN IMMEDIATE")
                exists = self._db.execute(
                    "SELECT size FROM objects WHERE cid=?", (cid,)
                ).fetchone()
                if exists is None:
                    used = int(self._db.execute(
                        "SELECT COALESCE(SUM(size), 0) FROM objects"
                    ).fetchone()[0])
                    if used + len(raw) > self.max_total_bytes:
                        raise ResourceLibraryError("resource library capacity exceeded")
                    self._db.execute(
                        "INSERT INTO objects(cid, size) VALUES(?, ?)", (cid, len(raw))
                    )
                self._db.execute(
                    """INSERT INTO manifests(
                        rid, revision, canonical_name, cid, size, media_type,
                        schema_id, schema_version, issued_at, expires_at,
                        publisher, signature
                    ) VALUES(?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                    (
                        manifest.rid, manifest.revision, manifest.canonical_name,
                        manifest.cid, manifest.size, manifest.media_type,
                        manifest.schema_id, manifest.schema_version,
                        manifest.issued_at, manifest.expires_at, manifest.publisher,
                        manifest.signature,
                    ),
                )
                self._db.executemany(
                    """INSERT INTO dependencies(rid, revision, dependency_rid)
                       VALUES(?, ?, ?)""",
                    [(manifest.rid, manifest.revision, dep)
                     for dep in manifest.dependencies],
                )
                self._db.execute("COMMIT")
            except Exception:
                if self._db.in_transaction:
                    self._db.execute("ROLLBACK")
                raise

    def load_manifests(self) -> dict[str, list[ResourceManifest]]:
        """Load metadata only; object bytes remain on disk until resolved."""
        from lweb_resource_engine import ResourceManifest

        with self._lock:
            rows = self._db.execute(
                """SELECT rid, revision, canonical_name, cid, size, media_type,
                          schema_id, schema_version, issued_at, expires_at,
                          publisher, signature
                   FROM manifests ORDER BY rid, revision"""
            ).fetchall()
            dependencies: dict[tuple[str, int], list[str]] = {}
            for rid, revision, dep in self._db.execute(
                """SELECT rid, revision, dependency_rid FROM dependencies
                   ORDER BY rid, revision, dependency_rid"""
            ):
                dependencies.setdefault((rid, revision), []).append(dep)
        result: dict[str, list[ResourceManifest]] = {}
        for row in rows:
            (rid, revision, name, cid, size, media_type, schema_id,
             schema_version, issued_at, expires_at, publisher, signature) = row
            manifest = ResourceManifest(
                canonical_name=name, rid=rid, revision=revision, cid=cid,
                size=size, media_type=media_type, schema_id=schema_id,
                schema_version=schema_version, issued_at=issued_at,
                expires_at=expires_at, publisher=publisher,
                dependencies=tuple(dependencies.get((rid, revision), ())),
                signature=bytes(signature) if signature is not None else None,
            )
            result.setdefault(rid, []).append(manifest)
        return result

    def get_object(self, cid: str) -> bytes | None:
        path = self._object_path(cid)
        with self._lock:
            row = self._db.execute(
                "SELECT size FROM objects WHERE cid=?", (cid,)
            ).fetchone()
        if row is None or not path.is_file():
            return None
        try:
            body = path.read_bytes()
        except OSError as exc:
            raise ResourceLibraryError(f"could not read object {cid}: {exc}") from exc
        if len(body) != int(row[0]) or hashlib.sha256(body).hexdigest() != cid:
            raise ResourceLibraryError(f"stored object failed CID/size verification: {cid}")
        return body

    def stats(self) -> dict[str, int]:
        with self._lock:
            objects, total = self._db.execute(
                "SELECT COUNT(*), COALESCE(SUM(size), 0) FROM objects"
            ).fetchone()
            manifests = self._db.execute("SELECT COUNT(*) FROM manifests").fetchone()[0]
            dependencies = self._db.execute("SELECT COUNT(*) FROM dependencies").fetchone()[0]
        return {
            "objects": int(objects), "object_bytes": int(total),
            "manifests": int(manifests), "dependencies": int(dependencies),
            "capacity_bytes": self.max_total_bytes,
        }

    def integrity_check(self, *, verify_objects: bool = True) -> dict[str, object]:
        with self._lock:
            database_result = self._db.execute("PRAGMA integrity_check").fetchone()[0]
            rows = self._db.execute(
                "SELECT cid FROM objects ORDER BY cid"
            ).fetchall() if verify_objects else []
        checked = 0
        missing: list[str] = []
        corrupt: list[str] = []
        for (cid,) in rows:
            path = self._object_path(cid)
            if not path.is_file():
                missing.append(cid)
                continue
            try:
                body = path.read_bytes()
            except OSError:
                missing.append(cid)
                continue
            checked += 1
            if hashlib.sha256(body).hexdigest() != cid:
                corrupt.append(cid)
        return {
            "database": str(database_result),
            "objects_checked": checked,
            "missing_objects": missing,
            "corrupt_objects": corrupt,
            "ok": database_result == "ok" and not missing and not corrupt,
        }

    def close(self) -> None:
        with self._lock:
            self._db.close()

    def __enter__(self) -> LWebResourceLibrary:
        return self

    def __exit__(self, exc_type, exc, traceback) -> None:
        self.close()
