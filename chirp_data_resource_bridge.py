"""Bind complete stateless Chirp Data Frame objects to LWeb resources.

CDF packet transport and reassembly stay separate from RP13 state semantics.
Only a fully reassembled KIND_OBJECT is published. The adapter does not treat
the CDF source field as authenticated identity.
"""
from __future__ import annotations

from dataclasses import dataclass

import chirp_data_codec as cdf
from chirp_data_runtime import FragmentAssembler
from lweb_resource_engine import LWebResourceEngine, ResourceError, ResourceManifest


@dataclass(frozen=True)
class CDFResourceReceipt:
    manifest: ResourceManifest
    source_id: int
    destination_id: int
    sequence: int
    kind: int
    received_at: int
    verification: str = "transport-unverified"


class CDFResourceBridge:
    """Stateless-per-object CDF receiver bound to a caller-owned resource engine."""

    def __init__(
        self,
        resources: LWebResourceEngine,
        *,
        namespace_authority: str,
        publisher_id: str,
        local_node_id: int | None = None,
        assembler: FragmentAssembler | None = None,
    ) -> None:
        if not isinstance(resources, LWebResourceEngine):
            raise TypeError("resources must be an LWebResourceEngine")
        if not isinstance(publisher_id, str) or not publisher_id:
            raise ValueError("publisher_id is required")
        authority = namespace_authority.lower() if isinstance(namespace_authority, str) else ""
        canonical = resources.canonicalize(f"lweb://{authority}/probe")
        self.authority = canonical[7:].split("/", 1)[0]
        if self.authority not in resources.namespaces:
            raise ResourceError("namespace must be installed before bridge creation")
        if local_node_id is not None and not 0 <= local_node_id <= 0xFFFE:
            raise ValueError("local_node_id must be a non-reserved u16")
        self.resources = resources
        self.publisher_id = publisher_id
        self.local_node_id = local_node_id
        self.assembler = assembler or FragmentAssembler(
            max_object_bytes=resources.max_resource_bytes
        )
        if self.assembler.max_object_bytes > resources.max_resource_bytes:
            raise ValueError("assembler object limit cannot exceed resource engine limit")

    def _resource_name(self, source_id: int, sequence: int) -> str:
        return f"lweb://{self.authority}/objects/{source_id:04x}/{sequence:04x}"

    def _next_revision(self, name: str) -> int:
        rid = self.resources.rid_for(name)
        previous = self.resources.manifests.get(rid, [])
        return max((item.revision for item in previous), default=0) + 1

    def ingest(
        self,
        packet: bytes,
        *,
        now_s: int,
        media_type: str = "application/octet-stream",
    ) -> CDFResourceReceipt | None:
        """Ingest one CDF packet; publish only when its complete object exists."""
        if not isinstance(now_s, int) or isinstance(now_s, bool) or now_s < 0:
            raise ValueError("now_s must be a non-negative integer")
        frame = cdf.decode(packet)
        if frame.kind != cdf.KIND_OBJECT:
            raise ValueError("only CDF KIND_OBJECT packets can publish LWeb resources")
        if frame.source == cdf.ANONYMOUS:
            raise ValueError("anonymous CDF objects cannot establish resource provenance")
        if self.local_node_id is not None and frame.destination not in (
            cdf.BROADCAST, self.local_node_id
        ):
            raise ValueError("CDF object is addressed to a different receiver")

        body = self.assembler.ingest(packet)
        if body is None:
            return None

        name = self._resource_name(frame.source, frame.sequence)
        manifest = self.resources.publish_local(
            name=name,
            body=body,
            revision=self._next_revision(name),
            media_type=media_type,
            issued_at=now_s,
            publisher=self.publisher_id,
        )
        return CDFResourceReceipt(
            manifest=manifest,
            source_id=frame.source,
            destination_id=frame.destination,
            sequence=frame.sequence,
            kind=frame.kind,
            received_at=now_s,
        )
