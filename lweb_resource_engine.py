"""LWeb Resource Engine candidate 2.

Transport-neutral, local-first resource resolution. This module deliberately
does not define RP13 frames, opcodes, or table bundle bytes. It consumes local
resource metadata and already-admitted RP13 semantic outcomes.
"""
from __future__ import annotations

import hashlib
import re
import unicodedata
from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Callable


_HEX64 = re.compile(r"[0-9a-f]{64}\Z")
_AUTHORITY = re.compile(r"[a-z0-9](?:[a-z0-9.-]{0,126}[a-z0-9])?\Z")
_ALLOWED_MEDIA = re.compile(r"[A-Za-z0-9!#$&^_.+-]+/[A-Za-z0-9!#$&^_.+-]+\Z")


class ResourceError(ValueError):
    pass


class ResolveStatus(str, Enum):
    FOUND_LOCAL_CURRENT = "FOUND_LOCAL_CURRENT"
    FOUND_LOCAL_STALE = "FOUND_LOCAL_STALE"
    FOUND_PEER_VERIFIED = "FOUND_PEER_VERIFIED"
    FOUND_GATEWAY_VERIFIED = "FOUND_GATEWAY_VERIFIED"
    NOT_FOUND = "NOT_FOUND"
    OFFLINE = "OFFLINE"
    EXPIRED = "EXPIRED"
    UNAUTHORIZED = "UNAUTHORIZED"
    UNTRUSTED_PUBLISHER = "UNTRUSTED_PUBLISHER"
    HASH_MISMATCH = "HASH_MISMATCH"
    SCHEMA_UNSUPPORTED = "SCHEMA_UNSUPPORTED"
    RESOURCE_TOO_LARGE = "RESOURCE_TOO_LARGE"
    DISCOVERY_LIMIT_REACHED = "DISCOVERY_LIMIT_REACHED"
    INVALID_NAME = "INVALID_NAME"
    INVALID_MANIFEST = "INVALID_MANIFEST"
    RP13_EVENT_REJECTED = "RP13_EVENT_REJECTED"
    RESOURCE_BINDING_MISSING = "RESOURCE_BINDING_MISSING"


@dataclass(frozen=True)
class ResolvePolicy:
    allow_stale: bool = False
    allow_unverified: bool = False
    allow_peer: bool = False
    allow_gateway: bool = False
    max_bytes: int = 1_048_576
    allowed_authorities: frozenset[str] | None = None


@dataclass(frozen=True)
class ResourceManifest:
    canonical_name: str
    rid: str
    revision: int
    cid: str
    size: int
    media_type: str
    schema_id: str | None
    schema_version: int | None
    issued_at: int
    expires_at: int | None
    publisher: str
    dependencies: tuple[str, ...] = ()
    signature: bytes | None = None


@dataclass(frozen=True)
class ResolveResult:
    status: ResolveStatus
    canonical_name: str | None = None
    rid: str | None = None
    cid: str | None = None
    revision: int | None = None
    media_type: str | None = None
    schema_id: str | None = None
    schema_version: int | None = None
    freshness: str = "unknown"
    publisher: str | None = None
    verification: str = "not-verified"
    provenance: str = "none"
    body: bytes = b""
    detail: str = ""


@dataclass
class _Namespace:
    allow_unsigned: bool
    verifier: Callable[[ResourceManifest], bool] | None


class LWebResourceEngine:
    """Reference local resolver; no peer, gateway, filesystem or network I/O."""

    def __init__(self, *, max_resource_bytes: int = 1_048_576,
                 max_dependencies: int = 32, max_dependency_depth: int = 8,
                 library: Any = None):
        if max_resource_bytes <= 0 or max_dependencies < 0 or max_dependency_depth < 1:
            raise ValueError("invalid resource engine limits")
        self.max_resource_bytes = int(max_resource_bytes)
        self.max_dependencies = int(max_dependencies)
        self.max_dependency_depth = int(max_dependency_depth)
        self.namespaces: dict[str, _Namespace] = {}
        self.schemas: set[tuple[str, int]] = set()
        self.library = library
        self.objects: dict[str, bytes] = {}
        self.manifests: dict[str, list[ResourceManifest]] = (
            library.load_manifests() if library is not None else {}
        )
        self.reverse_dependencies: dict[str, set[str]] = {}
        self._rebuild_reverse_dependencies()
        self._rp13_slot_bindings: dict[tuple[int, int, int], str] = {}

    def _rebuild_reverse_dependencies(self) -> None:
        """Index dependencies from each resource's latest accepted manifest only."""
        reverse: dict[str, set[str]] = {}
        for resource_rid, versions in self.manifests.items():
            if not versions:
                continue
            latest = max(versions, key=lambda item: item.revision)
            for dependency_rid in latest.dependencies:
                reverse.setdefault(dependency_rid, set()).add(resource_rid)
        self.reverse_dependencies = reverse

    @staticmethod
    def canonicalize(name: str) -> str:
        if not isinstance(name, str):
            raise ResourceError("resource name must be text")
        name = unicodedata.normalize("NFC", name)
        if not name.startswith("lweb://") or "?" in name or "#" in name:
            raise ResourceError("expected lweb://authority/path without query or fragment")
        rest = name[7:]
        authority, sep, path = rest.partition("/")
        authority = authority.lower()
        if not sep or not _AUTHORITY.fullmatch(authority) or not path:
            raise ResourceError("authority and non-empty path are required")
        if any(ord(ch) < 0x20 or ord(ch) == 0x7F for ch in name):
            raise ResourceError("control characters are forbidden")
        if "%" in name or "\\" in name or "\x00" in name:
            raise ResourceError("percent escapes, backslashes and NUL are forbidden")
        segments = path.split("/")
        if any(segment in ("", ".", "..") for segment in segments):
            raise ResourceError("empty and dot path segments are forbidden")
        return "lweb://" + authority + "/" + path

    @staticmethod
    def rid_for(canonical_name: str) -> str:
        canonical = LWebResourceEngine.canonicalize(canonical_name)
        return hashlib.sha256(canonical.encode("utf-8")).hexdigest()

    @staticmethod
    def cid_for(body: bytes) -> str:
        if not isinstance(body, (bytes, bytearray, memoryview)):
            raise ResourceError("resource body must be bytes")
        return hashlib.sha256(bytes(body)).hexdigest()

    def register_namespace(self, authority: str, *, allow_unsigned: bool = False,
                            verifier: Callable[[ResourceManifest], bool] | None = None) -> None:
        authority = authority.lower() if isinstance(authority, str) else ""
        if not _AUTHORITY.fullmatch(authority):
            raise ResourceError("invalid namespace authority")
        if allow_unsigned and verifier is not None:
            raise ResourceError("choose unsigned test mode or a signature verifier, not both")
        self.namespaces[authority] = _Namespace(bool(allow_unsigned), verifier)

    def register_schema(self, schema_id: str, version: int) -> None:
        if not isinstance(schema_id, str) or not schema_id or len(schema_id) > 128:
            raise ResourceError("invalid schema_id")
        if not isinstance(version, int) or isinstance(version, bool) or version < 1:
            raise ResourceError("schema version must be a positive integer")
        self.schemas.add((schema_id, version))

    def publish_local(self, *, name: str, body: bytes, revision: int,
                      media_type: str = "application/octet-stream",
                      schema_id: str | None = None, schema_version: int | None = None,
                      issued_at: int, expires_at: int | None = None,
                      publisher: str, dependencies=(), signature: bytes | None = None) -> ResourceManifest:
        canonical = self.canonicalize(name)
        authority = canonical[7:].split("/", 1)[0]
        namespace = self.namespaces.get(authority)
        if namespace is None:
            raise ResourceError("namespace is not installed")
        raw = bytes(body)
        if len(raw) > self.max_resource_bytes:
            raise ResourceError("resource exceeds configured maximum")
        if not isinstance(revision, int) or isinstance(revision, bool) or revision < 1:
            raise ResourceError("revision must be a positive integer")
        if not isinstance(issued_at, int) or isinstance(issued_at, bool) or issued_at < 0:
            raise ResourceError("issued_at must be a non-negative integer")
        if expires_at is not None and (not isinstance(expires_at, int) or expires_at <= issued_at):
            raise ResourceError("expires_at must be later than issued_at")
        if not isinstance(publisher, str) or not publisher or len(publisher) > 128:
            raise ResourceError("publisher is required")
        if not _ALLOWED_MEDIA.fullmatch(media_type):
            raise ResourceError("invalid media type")
        if (schema_id is None) != (schema_version is None):
            raise ResourceError("schema_id and schema_version must be supplied together")
        if schema_id is not None and (schema_id, schema_version) not in self.schemas:
            raise ResourceError("schema is not installed")
        deps = tuple(dependencies)
        if len(deps) > self.max_dependencies:
            raise ResourceError("dependency count exceeds limit")
        for dep in deps:
            if not isinstance(dep, str) or not _HEX64.fullmatch(dep):
                raise ResourceError("dependencies must be full lowercase SHA-256 RIDs")
        manifest = ResourceManifest(
            canonical, self.rid_for(canonical), revision, self.cid_for(raw), len(raw),
            media_type, schema_id, schema_version, issued_at, expires_at,
            publisher, deps, bytes(signature) if signature is not None else None,
        )
        if namespace.verifier is not None:
            if manifest.signature is None or not namespace.verifier(manifest):
                raise ResourceError("publisher signature verification failed")
        elif not namespace.allow_unsigned:
            raise ResourceError("unsigned publication is forbidden in this namespace")
        previous = self.manifests.get(manifest.rid, [])
        if previous and revision <= max(item.revision for item in previous):
            raise ResourceError("manifest revision must increase monotonically")
        self._check_dependency_graph(manifest.rid, deps)
        if self.library is not None:
            self.library.commit_resource(manifest, raw)
        else:
            self.objects[manifest.cid] = raw
        self.manifests.setdefault(manifest.rid, []).append(manifest)
        self._rebuild_reverse_dependencies()
        return manifest

    def _check_dependency_graph(self, rid: str, deps: tuple[str, ...]) -> None:
        graph = {
            rid: max(versions, key=lambda item: item.revision).dependencies
            for rid, versions in self.manifests.items() if versions
        }
        graph[rid] = deps
        visiting, visited = set(), set()

        def walk(node: str, depth: int) -> None:
            if depth > self.max_dependency_depth:
                raise ResourceError("dependency depth exceeds limit")
            if node in visiting:
                raise ResourceError("dependency cycle detected")
            if node in visited:
                return
            visiting.add(node)
            for child in graph.get(node, ()):
                walk(child, depth + 1)
            visiting.remove(node)
            visited.add(node)
        walk(rid, 0)

    def bind_rp13_slot(self, node_id: int, page_id: int, slot_id: int,
                       resource_name: str) -> None:
        if not (1 <= node_id <= 0xFFFE and 1 <= page_id <= 0xFF and 1 <= slot_id <= 0xFF):
            raise ResourceError("invalid RP13 node/page/slot binding")
        canonical = self.canonicalize(resource_name)
        self._rp13_slot_bindings[(node_id, page_id, slot_id)] = canonical

    def resolve_rp13_event(self, engine_result: Any, *, now_s: int,
                           policy: ResolvePolicy | None = None) -> ResolveResult:
        """Resolve only after RP13 has accepted and applied a semantic event."""
        outcome = getattr(engine_result, "outcome", None)
        if (not getattr(engine_result, "accepted", False) or outcome is None or
                not getattr(outcome, "applied", False) or
                getattr(getattr(outcome, "reason", None), "value", None) != "APPLIED"):
            return ResolveResult(ResolveStatus.RP13_EVENT_REJECTED,
                                 detail="RP13 event was not admitted and applied")
        if outcome.opcode not in (0x21, 0x23) or outcome.node_id is None or outcome.page_id is None or outcome.slot_id is None:
            return ResolveResult(ResolveStatus.RESOURCE_BINDING_MISSING,
                                 detail="event is not a resource-bound page patch")
        name = self._rp13_slot_bindings.get((outcome.node_id, outcome.page_id, outcome.slot_id))
        if name is None:
            return ResolveResult(ResolveStatus.RESOURCE_BINDING_MISSING,
                                 detail="no local resource binding for admitted RP13 slot")
        return self.resolve(name, now_s=now_s, policy=policy)

    def resolve(self, name: str, *, now_s: int,
                policy: ResolvePolicy | None = None) -> ResolveResult:
        policy = policy or ResolvePolicy()
        if not isinstance(now_s, int) or isinstance(now_s, bool) or now_s < 0:
            return ResolveResult(ResolveStatus.INVALID_MANIFEST, detail="now_s must be a non-negative integer")
        if not isinstance(policy.max_bytes, int) or isinstance(policy.max_bytes, bool) or policy.max_bytes < 0:
            return ResolveResult(ResolveStatus.INVALID_MANIFEST, detail="policy max_bytes must be a non-negative integer")
        try:
            canonical = self.canonicalize(name)
        except ResourceError as exc:
            return ResolveResult(ResolveStatus.INVALID_NAME, detail=str(exc))
        authority = canonical[7:].split("/", 1)[0]
        if policy.allowed_authorities is not None and authority not in policy.allowed_authorities:
            return ResolveResult(ResolveStatus.UNAUTHORIZED, canonical_name=canonical,
                                 detail="namespace is outside caller policy")
        namespace = self.namespaces.get(authority)
        if namespace is None:
            return ResolveResult(ResolveStatus.NOT_FOUND, canonical_name=canonical,
                                 detail="namespace is not installed")
        rid = self.rid_for(canonical)
        versions = self.manifests.get(rid, [])
        if not versions:
            if policy.allow_peer or policy.allow_gateway:
                return ResolveResult(ResolveStatus.OFFLINE, canonical_name=canonical,
                                     rid=rid, detail="no peer/gateway adapter is installed")
            return ResolveResult(ResolveStatus.NOT_FOUND, canonical_name=canonical, rid=rid)
        manifest = max(versions, key=lambda item: item.revision)
        if now_s < manifest.issued_at:
            return ResolveResult(ResolveStatus.INVALID_MANIFEST, canonical, rid,
                                 manifest.cid, manifest.revision, manifest.media_type,
                                 manifest.schema_id, manifest.schema_version,
                                 "not-yet-valid", manifest.publisher,
                                 "unverified", "local-cache",
                                 detail="manifest issue time is in the future")
        stale = manifest.expires_at is not None and now_s >= manifest.expires_at
        if stale and not policy.allow_stale:
            return ResolveResult(ResolveStatus.EXPIRED, canonical, rid, manifest.cid,
                                 manifest.revision, manifest.media_type,
                                 manifest.schema_id, manifest.schema_version,
                                 "expired", manifest.publisher, "unverified", "local-cache",
                                 detail="latest manifest has expired")
        if manifest.signature is None:
            if not namespace.allow_unsigned or not policy.allow_unverified:
                return ResolveResult(ResolveStatus.UNTRUSTED_PUBLISHER, canonical, rid,
                                     manifest.cid, manifest.revision, manifest.media_type,
                                     manifest.schema_id, manifest.schema_version,
                                     "stale" if stale else "current", manifest.publisher,
                                     "unsigned-test-namespace", "local-cache")
            verification = "UNSIGNED_TEST_NAMESPACE"
        else:
            if namespace.verifier is None or not namespace.verifier(manifest):
                return ResolveResult(ResolveStatus.UNTRUSTED_PUBLISHER, canonical, rid,
                                     manifest.cid, manifest.revision, manifest.media_type,
                                     manifest.schema_id, manifest.schema_version,
                                     "stale" if stale else "current", manifest.publisher,
                                     "signature-invalid", "local-cache")
            verification = "PUBLISHER_SIGNATURE_VERIFIED"
        if manifest.schema_id is not None and (manifest.schema_id, manifest.schema_version) not in self.schemas:
            return ResolveResult(ResolveStatus.SCHEMA_UNSUPPORTED, canonical, rid,
                                 manifest.cid, manifest.revision, manifest.media_type,
                                 manifest.schema_id, manifest.schema_version,
                                 "stale" if stale else "current", manifest.publisher,
                                 verification, "local-cache")
        if manifest.size > min(policy.max_bytes, self.max_resource_bytes):
            return ResolveResult(ResolveStatus.RESOURCE_TOO_LARGE, canonical, rid,
                                 manifest.cid, manifest.revision, manifest.media_type,
                                 manifest.schema_id, manifest.schema_version,
                                 "stale" if stale else "current", manifest.publisher,
                                 verification, "local-cache")
        body = self.objects.get(manifest.cid)
        if body is None and self.library is not None:
            try:
                body = self.library.get_object(manifest.cid)
            except Exception as exc:
                return ResolveResult(
                    ResolveStatus.HASH_MISMATCH, canonical, rid, manifest.cid,
                    manifest.revision, manifest.media_type, manifest.schema_id,
                    manifest.schema_version, "stale" if stale else "current",
                    manifest.publisher, verification, "local-library",
                    detail=f"persistent object failed integrity verification: {exc}",
                )
        if body is None:
            return ResolveResult(ResolveStatus.OFFLINE, canonical, rid, manifest.cid,
                                 manifest.revision, manifest.media_type,
                                 manifest.schema_id, manifest.schema_version,
                                 "stale" if stale else "current", manifest.publisher,
                                 verification, "local-cache", detail="content bytes are absent")
        if len(body) != manifest.size or self.cid_for(body) != manifest.cid:
            return ResolveResult(ResolveStatus.HASH_MISMATCH, canonical, rid,
                                 manifest.cid, manifest.revision, manifest.media_type,
                                 manifest.schema_id, manifest.schema_version,
                                 "stale" if stale else "current", manifest.publisher,
                                 verification, "local-cache", detail="cached bytes failed CID/size validation")
        status = ResolveStatus.FOUND_LOCAL_STALE if stale else ResolveStatus.FOUND_LOCAL_CURRENT
        return ResolveResult(status, canonical, rid, manifest.cid, manifest.revision,
                             manifest.media_type, manifest.schema_id,
                             manifest.schema_version, "stale" if stale else "current",
                             manifest.publisher, verification, "local-cache", body)

    def dependents_of(self, rid_or_cid: str) -> tuple[str, ...]:
        return tuple(sorted(self.reverse_dependencies.get(rid_or_cid, ())))

    def resource_inventory(self, *, node_id: str | None = None) -> dict[str, Any]:
        """Return a compact background-sync snapshot of this Resource Manager cache."""
        from lweb_resource_sync import build_inventory
        return build_inventory(self, node_id=node_id)

    def compare_peer_inventory(self, peer_inventory: Any):
        """Compare a peer snapshot without fetching or replacing local content."""
        from lweb_resource_sync import compare_inventories
        return compare_inventories(self.resource_inventory(), peer_inventory)

    def peer_fetch_candidates(self, peer_inventory: Any, *, max_bytes: int = 1_048_576):
        """Suggest bounded peer fetches; policy and transport must still approve them."""
        from lweb_resource_sync import plan_fetch_candidates
        return plan_fetch_candidates(self.compare_peer_inventory(peer_inventory), max_bytes=max_bytes)
