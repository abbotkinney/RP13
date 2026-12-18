"""Optional Reticulum transport adapter for the canonical LWeb Resource Engine.

RP13, LWeb resource names/manifests, and topology remain authoritative. This
module only maps a verified Reticulum Link + Resource transfer to and from
already-published LWeb resources. Reticulum is an optional runtime dependency.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Callable, Mapping
import time

from lweb_resource_engine import (
    LWebResourceEngine,
    ResolvePolicy,
    ResolveStatus,
    ResourceError,
    ResourceManifest,
)


WIRE_METADATA_VERSION = 1
DEFAULT_APP_NAME = "lweb"
DEFAULT_DESTINATION_ASPECT = "resource"


class ReticulumAdapterError(ValueError):
    """A Reticulum/LWeb transfer could not be safely admitted."""


@dataclass(frozen=True)
class ReticulumTransferReceipt:
    manifest: ResourceManifest
    peer_identity_hash: bytes
    duplicate: bool = False
    transport: str = "reticulum"


class LWebReticulumAdapter:
    """Bridge Reticulum's reliable Resource API to one LWeb resource namespace.

    trusted_peers maps 16-byte Reticulum identity hashes to the publisher ID
    that identity is allowed to publish in this namespace. Empty means no
    inbound resources are accepted. RP13 node IDs and Reticulum destination
    hashes are never conflated.

    The caller owns the process-wide RNS.Reticulum instance and its config.
    This adapter does not start, stop, or reconfigure Reticulum interfaces.
    """

    def __init__(
        self,
        resources: LWebResourceEngine,
        *,
        namespace_authority: str,
        publisher_id: str,
        identity: Any,
        trusted_peers: Mapping[bytes, str] | None = None,
        max_transfer_bytes: int | None = None,
        rns: Any = None,
        clock: Callable[[], float] = time.time,
        on_receive: Callable[[ReticulumTransferReceipt], None] | None = None,
        on_link: Callable[[Any], None] | None = None,
    ) -> None:
        if not isinstance(resources, LWebResourceEngine):
            raise TypeError("resources must be an LWebResourceEngine")
        if not isinstance(publisher_id, str) or not publisher_id or len(publisher_id) > 128:
            raise ValueError("publisher_id must be non-empty text of at most 128 characters")
        if identity is None:
            raise ValueError("a persistent Reticulum identity is required")
        authority = namespace_authority.lower() if isinstance(namespace_authority, str) else ""
        canonical = resources.canonicalize(f"lweb://{authority}/probe")
        authority = canonical[7:].split("/", 1)[0]
        if authority not in resources.namespaces:
            raise ResourceError("namespace must be registered before the Reticulum adapter")
        limit = resources.max_resource_bytes if max_transfer_bytes is None else max_transfer_bytes
        if isinstance(limit, bool) or not isinstance(limit, int) or limit < 1:
            raise ValueError("max_transfer_bytes must be a positive integer")
        if limit > resources.max_resource_bytes:
            raise ValueError("max_transfer_bytes cannot exceed the Resource Engine limit")

        normalized_peers: dict[bytes, str] = {}
        for peer_hash, peer_publisher in (trusted_peers or {}).items():
            if not isinstance(peer_hash, bytes) or len(peer_hash) != 16:
                raise ValueError("trusted peer keys must be 16-byte Reticulum identity hashes")
            if not isinstance(peer_publisher, str) or not peer_publisher or len(peer_publisher) > 128:
                raise ValueError("trusted peer publisher IDs must be non-empty text up to 128 characters")
            normalized_peers[bytes(peer_hash)] = peer_publisher

        self.resources = resources
        self.authority = authority
        self.publisher_id = publisher_id
        self.identity = identity
        self.trusted_peers = normalized_peers
        self.max_transfer_bytes = limit
        self.rns = rns or self._import_rns()
        self.clock = clock
        self.on_receive = on_receive
        self.on_link = on_link
        self.destination = None
        self.links: dict[bytes, Any] = {}
        self.receipts: list[ReticulumTransferReceipt] = []
        self.errors: list[str] = []

    @staticmethod
    def _import_rns():
        try:
            import RNS  # type: ignore
        except ImportError as exc:
            raise RuntimeError(
                "Reticulum is optional; install the rns package to use this adapter"
            ) from exc
        return RNS

    @staticmethod
    def _identity_hash(identity: Any) -> bytes | None:
        value = getattr(identity, "hash", None)
        if isinstance(value, bytes) and len(value) == 16:
            return value
        return None

    def _peer_hash_for_link(self, link: Any) -> bytes | None:
        """Resolve the authenticated peer on either side of a Reticulum Link."""
        remote = None
        try:
            remote = link.get_remote_identity()
        except Exception:
            remote = None
        peer_hash = self._identity_hash(remote) if remote is not None else None
        if peer_hash is not None:
            return peer_hash

        # The initiator knows the identity bound to the destination it dialled.
        # The responder learns the initiator after LINKIDENTIFY.
        if getattr(link, "initiator", False):
            destination = getattr(link, "destination", None)
            identity = getattr(destination, "identity", None)
            return self._identity_hash(identity) if identity is not None else None
        return None

    def start(self, *, announce: bool = True, app_data: bytes = b"LWEB-RESOURCE\x01") -> Any:
        """Register the inbound LWeb resource destination on an initialized RNS."""
        if self.destination is not None:
            return self.destination
        destination = self.rns.Destination(
            self.identity,
            self.rns.Destination.IN,
            self.rns.Destination.SINGLE,
            DEFAULT_APP_NAME,
            DEFAULT_DESTINATION_ASPECT,
        )
        destination.set_link_established_callback(self._on_link_established)
        self.destination = destination
        if announce:
            destination.announce(app_data=bytes(app_data))
        return destination

    def connect(self, destination_hash: bytes) -> Any:
        """Establish an outgoing link to a previously discovered RNS destination."""
        if not isinstance(destination_hash, bytes) or len(destination_hash) != 16:
            raise ValueError("destination_hash must be a 16-byte Reticulum destination hash")
        remote_identity = self.rns.Identity.recall(destination_hash)
        if remote_identity is None:
            raise ReticulumAdapterError("Reticulum has no announced identity for that destination")
        destination = self.rns.Destination(
            remote_identity,
            self.rns.Destination.OUT,
            self.rns.Destination.SINGLE,
            DEFAULT_APP_NAME,
            DEFAULT_DESTINATION_ASPECT,
        )
        return self.rns.Link(destination, established_callback=self._on_link_established)

    def _on_link_established(self, link: Any) -> None:
        self._bind_link(link)
        if getattr(link, "initiator", False):
            # Only the initiator can identify itself over the encrypted link.
            link.identify(self.identity)
        if self.on_link is not None:
            self.on_link(link)

    def _bind_link(self, link: Any) -> None:
        link.set_resource_strategy(self.rns.Link.ACCEPT_APP)
        link.set_resource_callback(self._accept_resource)
        link.set_resource_concluded_callback(self._receive_complete)
        link_hash = getattr(link, "link_id", None)
        if isinstance(link_hash, bytes):
            self.links[link_hash] = link

    def _accept_resource(self, advertisement: Any) -> bool:
        """Admission callback: reject unknown peers and oversized transfers early."""
        link = getattr(advertisement, "link", None)
        if link is None:
            return False
        peer_hash = self._peer_hash_for_link(link)
        if peer_hash not in self.trusted_peers:
            return False
        try:
            size = advertisement.get_data_size()
        except Exception:
            return False
        return isinstance(size, int) and not isinstance(size, bool) and 0 <= size <= self.max_transfer_bytes

    def _manifest_metadata(self, manifest: ResourceManifest) -> dict[str, Any]:
        """Compact MessagePack metadata; never JSON and never an RP13 frame."""
        return {
            "v": WIRE_METADATA_VERSION,
            "n": manifest.canonical_name,
            "r": manifest.rid,
            "q": manifest.revision,
            "c": manifest.cid,
            "z": manifest.size,
            "m": manifest.media_type,
            "si": manifest.schema_id,
            "sv": manifest.schema_version,
            "i": manifest.issued_at,
            "e": manifest.expires_at,
            "p": manifest.publisher,
            "d": list(manifest.dependencies),
            "s": manifest.signature,
        }

    def send_resource(
        self,
        link: Any,
        resource_name: str,
        *,
        progress_callback: Callable[[Any], None] | None = None,
        completion_callback: Callable[[Any], None] | None = None,
        auto_compress: bool = True,
    ) -> Any:
        """Send a locally published resource using Reticulum's reliable transfer."""
        peer_hash = self._peer_hash_for_link(link)
        if peer_hash not in self.trusted_peers:
            raise ReticulumAdapterError("destination identity is not in this faction's trusted-peer registry")
        canonical = self.resources.canonicalize(resource_name)
        resolved = self.resources.resolve(
            canonical,
            now_s=int(self.clock()),
            policy=ResolvePolicy(allow_unverified=True, max_bytes=self.max_transfer_bytes),
        )
        if resolved.status != ResolveStatus.FOUND_LOCAL_CURRENT:
            raise ReticulumAdapterError(
                f"resource is not locally exportable under Resource Engine policy: {resolved.status}"
            )
        rid = self.resources.rid_for(canonical)
        versions = self.resources.manifests.get(rid, [])
        if not versions:
            raise ReticulumAdapterError("resource has no local manifest")
        manifest = max(versions, key=lambda item: item.revision)
        if manifest.publisher != self.publisher_id:
            raise ReticulumAdapterError("first-version sender may only export resources published by this host")
        body = resolved.body
        if not body and manifest.size != 0:
            raise ReticulumAdapterError("resolved resource has no local content bytes")
        if len(body) > self.max_transfer_bytes or len(body) != manifest.size:
            raise ReticulumAdapterError("resource size is outside the transfer policy or manifest")
        if self.resources.cid_for(body) != manifest.cid:
            raise ReticulumAdapterError("local resource content failed CID verification")

        def completed(resource: Any) -> None:
            if completion_callback is not None:
                completion_callback(resource)

        return self.rns.Resource(
            body,
            link,
            metadata=self._manifest_metadata(manifest),
            auto_compress=bool(auto_compress),
            callback=completed,
            progress_callback=progress_callback,
        )

    def _receive_complete(self, resource: Any) -> None:
        """Verify completed RNS transfer and publish it through normal LWeb rules."""
        try:
            if getattr(resource, "status", None) != self.rns.Resource.COMPLETE:
                raise ReticulumAdapterError("Reticulum resource did not complete successfully")
            link = getattr(resource, "link", None)
            peer_hash = self._peer_hash_for_link(link) if link is not None else None
            expected_publisher = self.trusted_peers.get(peer_hash)
            if expected_publisher is None:
                raise ReticulumAdapterError("completed resource came from an untrusted Reticulum identity")
            metadata = getattr(resource, "metadata", None)
            if not isinstance(metadata, dict) or metadata.get("v") != WIRE_METADATA_VERSION:
                raise ReticulumAdapterError("missing or unsupported LWeb resource metadata")

            name = self.resources.canonicalize(metadata.get("n"))
            rid = metadata.get("r")
            revision = metadata.get("q")
            cid = metadata.get("c")
            size = metadata.get("z")
            media_type = metadata.get("m")
            publisher = metadata.get("p")
            issued_at = metadata.get("i")
            expires_at = metadata.get("e")
            schema_id = metadata.get("si")
            schema_version = metadata.get("sv")
            dependencies = metadata.get("d", [])
            signature = metadata.get("s")

            if publisher != expected_publisher:
                raise ReticulumAdapterError("publisher metadata does not match the authenticated peer policy")
            if not isinstance(rid, str) or rid != self.resources.rid_for(name):
                raise ReticulumAdapterError("resource RID does not match its canonical name")
            if not isinstance(cid, str) or len(cid) != 64:
                raise ReticulumAdapterError("invalid resource CID")
            for label, value in (("revision", revision), ("size", size), ("issued_at", issued_at)):
                if isinstance(value, bool) or not isinstance(value, int) or value < (1 if label == "revision" else 0):
                    raise ReticulumAdapterError(f"invalid manifest {label}")
            if size > self.max_transfer_bytes:
                raise ReticulumAdapterError("resource exceeds configured transfer limit")
            if not isinstance(media_type, str):
                raise ReticulumAdapterError("invalid resource media type")
            if expires_at is not None and (isinstance(expires_at, bool) or not isinstance(expires_at, int)):
                raise ReticulumAdapterError("invalid manifest expiry")
            if (schema_id is None) != (schema_version is None):
                raise ReticulumAdapterError("schema ID and version must be supplied together")
            if schema_version is not None and (isinstance(schema_version, bool) or not isinstance(schema_version, int)):
                raise ReticulumAdapterError("invalid schema version")
            if not isinstance(dependencies, (list, tuple)) or any(not isinstance(dep, str) for dep in dependencies):
                raise ReticulumAdapterError("invalid resource dependencies")
            if signature is not None and not isinstance(signature, bytes):
                raise ReticulumAdapterError("invalid manifest signature")

            data = getattr(resource, "data", None)
            if data is None or not hasattr(data, "read"):
                raise ReticulumAdapterError("completed Reticulum resource has no readable content")
            data.seek(0)
            body = data.read(self.max_transfer_bytes + 1)
            if not isinstance(body, bytes) or len(body) != size or len(body) > self.max_transfer_bytes:
                raise ReticulumAdapterError("received body length does not match the manifest")
            if self.resources.cid_for(body) != cid:
                raise ReticulumAdapterError("received body failed content hash verification")

            existing = self.resources.manifests.get(rid, [])
            for previous in existing:
                if previous.revision == revision:
                    if previous.cid == cid:
                        receipt = ReticulumTransferReceipt(previous, peer_hash, duplicate=True)
                        self.receipts.append(receipt)
                        if self.on_receive is not None:
                            self.on_receive(receipt)
                        return receipt
                    raise ReticulumAdapterError("same resource revision already exists with different content")
            if existing and revision <= max(item.revision for item in existing):
                raise ReticulumAdapterError("incoming resource revision is older than the local latest revision")

            manifest = self.resources.publish_local(
                name=name,
                body=body,
                revision=revision,
                media_type=media_type,
                schema_id=schema_id,
                schema_version=schema_version,
                issued_at=issued_at,
                expires_at=expires_at,
                publisher=publisher,
                dependencies=tuple(dependencies),
                signature=signature,
            )
            receipt = ReticulumTransferReceipt(manifest, peer_hash)
            self.receipts.append(receipt)
            if self.on_receive is not None:
                self.on_receive(receipt)
            return receipt
        except Exception as exc:
            self.errors.append(str(exc))
            return None
