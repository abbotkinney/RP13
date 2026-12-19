"""Cache-first inventory comparison for LWeb resources; no network I/O."""
from __future__ import annotations
import re
from dataclasses import dataclass
from enum import Enum
from typing import Any, Mapping

_HEX64 = re.compile(r"[0-9a-f]{64}\Z")
_SCHEMA = "lweb.resource.inventory/1"
_MAX_RESOURCES = 10000
_MAX_REVISIONS = 256
_MAX_TOTAL_REVISIONS = 100000


class InventoryError(ValueError):
    pass


class CacheState(str, Enum):
    MATCHED = "MATCHED"
    MISSING_LOCAL = "MISSING_LOCAL"
    MISSING_REMOTE = "MISSING_REMOTE"
    UPDATE_CANDIDATE = "UPDATE_CANDIDATE"
    REMOTE_STALE = "REMOTE_STALE"
    CONFLICT = "CONFLICT"


@dataclass(frozen=True)
class CacheDifference:
    rid: str
    state: CacheState
    local_revision: int | None
    remote_revision: int | None
    local_cid: str | None
    remote_cid: str | None
    detail: str = ""

    def as_dict(self) -> dict[str, Any]:
        return {"rid": self.rid, "state": self.state.value,
                "local_revision": self.local_revision,
                "remote_revision": self.remote_revision,
                "local_cid": self.local_cid, "remote_cid": self.remote_cid,
                "detail": self.detail}


def build_inventory(resource_engine: Any, *, node_id: str | None = None) -> dict[str, Any]:
    """Snapshot the existing Resource Manager manifest cache."""
    manifests = getattr(resource_engine, "manifests", None)
    if not isinstance(manifests, dict):
        raise InventoryError("resource engine does not expose a manifest cache")
    if len(manifests) > _MAX_RESOURCES:
        raise InventoryError("resource count exceeds inventory limit")
    resources = []
    total_revisions = 0
    for rid, versions in sorted(manifests.items()):
        if not isinstance(rid, str) or not _HEX64.fullmatch(rid):
            raise InventoryError("resource cache contains an invalid RID")
        if not isinstance(versions, (list, tuple)) or not versions:
            continue
        if len(versions) > _MAX_REVISIONS:
            raise InventoryError("revision history exceeds per-resource limit")
        total_revisions += len(versions)
        if total_revisions > _MAX_TOTAL_REVISIONS:
            raise InventoryError("total revision count exceeds inventory limit")
        rows = []
        for m in sorted(versions, key=lambda item: item.revision):
            rows.append({
                "revision": m.revision, "cid": m.cid, "size": m.size,
                "canonical_name": m.canonical_name, "publisher": m.publisher,
                "issued_at": m.issued_at, "expires_at": m.expires_at,
                "schema_id": m.schema_id, "schema_version": m.schema_version,
            })
        resources.append({"rid": rid, "versions": rows})
    result = {"schema": _SCHEMA, "version": 1, "resources": resources}
    if node_id is not None:
        if not isinstance(node_id, str) or not node_id or len(node_id) > 128:
            raise InventoryError("node_id must be non-empty text up to 128 characters")
        result["node_id"] = node_id
    return result


def _normalize(inventory: Mapping[str, Any]) -> dict[str, dict[int, dict[str, Any]]]:
    if not isinstance(inventory, Mapping) or inventory.get("schema") != _SCHEMA or inventory.get("version") != 1:
        raise InventoryError("unsupported inventory schema or version")
    records = inventory.get("resources")
    if not isinstance(records, list) or len(records) > _MAX_RESOURCES:
        raise InventoryError("resources must be a bounded list")
    result = {}
    total_revisions = 0
    for record in records:
        if not isinstance(record, Mapping):
            raise InventoryError("resource record must be an object")
        rid, versions = record.get("rid"), record.get("versions")
        if not isinstance(rid, str) or not _HEX64.fullmatch(rid) or rid in result:
            raise InventoryError("invalid or duplicate resource RID")
        if not isinstance(versions, list) or not versions or len(versions) > _MAX_REVISIONS:
            raise InventoryError("versions must be a non-empty bounded list")
        total_revisions += len(versions)
        if total_revisions > _MAX_TOTAL_REVISIONS:
            raise InventoryError("total revision count exceeds inventory limit")
        history = {}
        for item in versions:
            if not isinstance(item, Mapping):
                raise InventoryError("revision record must be an object")
            rev, cid, size = item.get("revision"), item.get("cid"), item.get("size")
            if isinstance(rev, bool) or not isinstance(rev, int) or rev < 1 or rev in history:
                raise InventoryError("revision must be unique and positive")
            if not isinstance(cid, str) or not _HEX64.fullmatch(cid):
                raise InventoryError("invalid content CID")
            if isinstance(size, bool) or not isinstance(size, int) or size < 0:
                raise InventoryError("invalid resource size")
            if not isinstance(item.get("canonical_name"), str) or not item["canonical_name"].startswith("lweb://"):
                raise InventoryError("invalid canonical resource name")
            if not isinstance(item.get("publisher"), str) or not item["publisher"] or len(item["publisher"]) > 128:
                raise InventoryError("invalid publisher")
            history[rev] = dict(item)
        if list(history) != sorted(history):
            raise InventoryError("revision history must be ordered ascending")
        result[rid] = history
    return result


def compare_inventories(local: Mapping[str, Any],
                        remote: Mapping[str, Any]) -> list[CacheDifference]:
    """Find differences; a higher revision is not proof of trust or freshness."""
    left, right = _normalize(local), _normalize(remote)
    out = []
    for rid in sorted(set(left) | set(right)):
        a, b = left.get(rid), right.get(rid)
        if a is None:
            newest = b[max(b)]
            out.append(CacheDifference(rid, CacheState.MISSING_LOCAL, None,
                max(b), None, newest["cid"], "peer has a resource absent locally"))
            continue
        if b is None:
            newest = a[max(a)]
            out.append(CacheDifference(rid, CacheState.MISSING_REMOTE, max(a),
                None, newest["cid"], None, "peer does not advertise the local resource"))
            continue
        local_rev, remote_rev = max(a), max(b)
        stable = ("cid", "size", "canonical_name", "publisher", "issued_at",
                  "expires_at", "schema_id", "schema_version")
        def same_manifest(x, y):
            return all(x.get(key) == y.get(key) for key in stable)
        history_conflict = any(
            not same_manifest(a[rev], b[rev]) for rev in (set(a) & set(b))
        )
        local_latest, remote_latest = a[local_rev], b[remote_rev]
        if history_conflict:
            out.append(CacheDifference(rid, CacheState.CONFLICT, local_rev, remote_rev,
                local_latest["cid"], remote_latest["cid"],
                "a shared revision has conflicting content or manifest metadata"))
        elif local_rev == remote_rev and same_manifest(local_latest, remote_latest):
            out.append(CacheDifference(rid, CacheState.MATCHED, local_rev, remote_rev,
                local_latest["cid"], remote_latest["cid"],
                "current revision and content match"))
        elif remote_rev > local_rev and local_rev in b and same_manifest(a[local_rev], b[local_rev]):
            out.append(CacheDifference(rid, CacheState.UPDATE_CANDIDATE, local_rev,
                remote_rev, local_latest["cid"], remote_latest["cid"],
                "peer has a higher revision based on a shared revision; verify manifest and publisher before fetching"))
        elif local_rev > remote_rev and remote_rev in a and same_manifest(a[remote_rev], b[remote_rev]):
            out.append(CacheDifference(rid, CacheState.REMOTE_STALE, local_rev,
                remote_rev, local_latest["cid"], remote_latest["cid"],
                "peer has a lower revision based on a shared revision; do not downgrade local cache"))
        else:
            out.append(CacheDifference(rid, CacheState.CONFLICT, local_rev, remote_rev,
                local_latest["cid"], remote_latest["cid"],
                "no matching revision establishes a safe common history"))
    return out


def plan_fetch_candidates(differences: list[CacheDifference], *,
                          max_bytes: int = 1_048_576) -> list[dict[str, Any]]:
    """Suggest bounded fetches; never downloads, installs, or authorizes."""
    if isinstance(max_bytes, bool) or not isinstance(max_bytes, int) or max_bytes < 0:
        raise InventoryError("max_bytes must be a non-negative integer")
    return [{"rid": d.rid, "expected_revision": d.remote_revision,
             "expected_cid": d.remote_cid, "max_bytes": max_bytes,
             "requires_manifest_verification": True,
             "requires_authorization": True}
            for d in differences
            if d.state in (CacheState.MISSING_LOCAL, CacheState.UPDATE_CANDIDATE)]


class LWebResourceSync:
    """Facade over the existing Resource Manager cache."""
    def __init__(self, resource_engine: Any, *, node_id: str | None = None):
        self.resource_engine, self.node_id = resource_engine, node_id

    def inventory(self) -> dict[str, Any]:
        return build_inventory(self.resource_engine, node_id=self.node_id)

    def compare(self, peer_inventory: Mapping[str, Any]) -> list[CacheDifference]:
        return compare_inventories(self.inventory(), peer_inventory)

    def fetch_plan(self, peer_inventory: Mapping[str, Any], *,
                   max_bytes: int = 1_048_576) -> list[dict[str, Any]]:
        return plan_fetch_candidates(self.compare(peer_inventory), max_bytes=max_bytes)
