#!/usr/bin/env python3
"""RP-13/LWeb13 bus for 13-byte base frames and 14-byte MNP packets.

The binary RP13 WebSocket and UDP relay remain byte-for-byte unchanged.
The separate topology WebSocket carries host-generated JSON snapshots; it is
not an RP13 wire protocol and never accepts raw frames.
"""
import argparse
import asyncio
import json
import signal
from contextlib import AsyncExitStack
import time
from pathlib import Path

import websockets
from rp13_codec import FRAME_SIZE, MNP_FRAME_SIZE, decode, decode_mnp
from lora_link_gateway import LoRaLinkGateway

CLIENTS = set()
STATUS_CLIENTS = set()
TOPOLOGY_CLIENTS = set()
UDP_TRANSPORT = None
UDP_HOST = "127.0.0.1"
UDP_PORT = 9150
RUNTIME = None
GRAPH_RUNTIME = None
GRAPHQL_SCHEMA = None
GRAPH_IDENTITY_VERIFIER = None
RESOURCE_LIBRARY = None
PEER_IDS = {}
AMBIGUOUS_PEERS = set()
INGRESS_TRANSPORT = "udp"
SERIAL_SOURCE_ADDR = ("127.0.0.1", 9151)
SERIAL_PEER_ID = None
SERIAL_INGRESS_TRANSPORT = "rf"
LORA_GATEWAY = None
LORA_RETRY_TASK = None
FAX_BRIDGE = None
FAX_COLLECTOR = None
CDF_BRIDGE = None


def decode_packet(frame):
    return (decode_mnp(frame, strict=False) if len(frame) == MNP_FRAME_SIZE
            else decode(frame, strict=False))

def valid(frame):
    return decode_packet(frame) is not None


async def fanout(frame):
    stale = []
    for ws in tuple(CLIENTS):
        try:
            await ws.send(frame)
        except Exception:
            stale.append(ws)
    for ws in stale:
        CLIENTS.discard(ws)

async def fanout_status(payload):
    message = json.dumps(payload, separators=(",", ":"), sort_keys=True)
    stale = []
    for ws in tuple(STATUS_CLIENTS):
        try:
            await ws.send(message)
        except Exception:
            stale.append(ws)
    for ws in stale:
        CLIENTS.discard(ws)


def lora_ack_received(destination, sequence, remaining):
    asyncio.create_task(fanout_status({
        "type": "lora_ack", "destination": destination,
        "sequence": sequence, "remaining": remaining,
    }))


def lora_frame_failed(destination, sequence, remaining):
    asyncio.create_task(fanout_status({
        "type": "lora_delivery_failed", "destination": destination,
        "sequence": sequence, "remaining": remaining,
    }))


def publish_topology_resource():
    """Persist the current topology graph as a normal LWeb resource."""
    if RUNTIME is None or RUNTIME.resource_engine is None:
        return None
    resources = RUNTIME.resource_engine
    name = "lweb://system/topology/current.json"
    rid = resources.rid_for(name)
    versions = resources.manifests.get(rid, [])
    revision = max((item.revision for item in versions), default=0) + 1
    body = json.dumps(RUNTIME.snapshot(), separators=(",", ":"), sort_keys=True).encode("utf-8")
    return resources.publish_local(
        name=name, body=body, revision=revision, media_type="application/json",
        issued_at=int(time.time()), publisher="rp13-host",
    )


def record_resource_manifest(manifest, source_node_id=None):
    """Project a committed LWeb resource into the shared topology graph."""
    if RUNTIME is None:
        return
    resource_id = f"resource:{manifest.rid}"
    RUNTIME.nodes[resource_id] = {
        "id": resource_id, "label": manifest.canonical_name,
        "kind": "lweb-resource", "source": "lweb-resource-engine",
        "source_record_id": manifest.rid, "evidence": "resolved",
        "memory": "operational", "trust": "local-publisher",
        "availability": "found-local-current", "authorization": "not-authorized",
        "metadata": {"rid": manifest.rid, "cid": manifest.cid,
                     "revision": manifest.revision, "mediaType": manifest.media_type,
                     "publisher": manifest.publisher, "size": manifest.size},
    }
    if source_node_id is not None and f"rp13:{source_node_id}" in RUNTIME.nodes:
        link_id = f"rp13-resource:{source_node_id}:{manifest.rid}"
        RUNTIME.links[link_id] = {
            "id": link_id, "from": f"rp13:{source_node_id}", "to": resource_id,
            "kind": "rp13-resource-publication", "source": "lweb-resource-engine",
            "evidence": "resolved", "authorization": "not-authorized",
        }
    RUNTIME.revision += 1


def record_reticulum_peer(link):
    """Project an observed Reticulum identity/link into the shared topology graph."""
    if RUNTIME is None or RETICULUM_ADAPTER is None:
        return None
    peer_hash = RETICULUM_ADAPTER._peer_hash_for_link(link)
    if peer_hash is None:
        return None
    local_hash = getattr(RETICULUM_ADAPTER.identity, "hash", None)
    if not isinstance(local_hash, bytes) or len(local_hash) != 16:
        return None
    peer_hex, local_hex = peer_hash.hex(), local_hash.hex()
    peer_id, local_id = f"reticulum:{peer_hex}", f"reticulum:{local_hex}"
    publisher = RETICULUM_ADAPTER.trusted_peers.get(peer_hash)
    now_ms = int(time.time() * 1000)
    RUNTIME.nodes[local_id] = {
        "id": local_id, "label": "Local Reticulum identity",
        "kind": "reticulum-peer", "source": "reticulum",
        "source_record_id": local_hex, "evidence": "observed",
        "memory": "operational", "trust": "local-identity",
        "availability": "connected", "transports": ["reticulum"],
        "last_seen_ms": now_ms, "authorization": "local-transport-identity",
    }
    RUNTIME.nodes[peer_id] = {
        "id": peer_id, "label": publisher or f"Reticulum peer {peer_hex[:8]}",
        "kind": "reticulum-peer", "source": "reticulum",
        "source_record_id": peer_hex, "evidence": "observed",
        "memory": "operational",
        "trust": "trusted-peer-identity" if publisher else "identity-observed",
        "availability": "connected", "transports": ["reticulum"],
        "last_seen_ms": now_ms,
        "authorization": f"namespace-publisher:{publisher}" if publisher else "not-authorized",
    }
    link_id = f"reticulum-link:{local_hex}:{peer_hex}"
    RUNTIME.links[link_id] = {
        "id": link_id, "from": local_id, "to": peer_id,
        "kind": "reticulum-link", "source": "reticulum",
        "evidence": "observed", "last_seen_ms": now_ms,
        "transport": "reticulum", "authorization": "not-authorized",
    }
    RUNTIME.revision += 1
    return peer_id


def record_reticulum_resource(receipt):
    """Attach a verified incoming LWeb manifest to its Reticulum source identity."""
    peer_id = f"reticulum:{receipt.peer_identity_hash.hex()}"
    record_resource_manifest(receipt.manifest)
    if RUNTIME is None:
        return
    resource_id = f"resource:{receipt.manifest.rid}"
    link_id = f"reticulum-resource:{receipt.peer_identity_hash.hex()}:{receipt.manifest.rid}"
    RUNTIME.links[link_id] = {
        "id": link_id, "from": peer_id, "to": resource_id,
        "kind": "reticulum-resource-transfer", "source": "reticulum",
        "evidence": "observed", "last_seen_ms": int(time.time() * 1000),
        "transport": "reticulum", "authorization": "not-authorized",
        "metadata": {"duplicate": bool(receipt.duplicate)},
    }
    RUNTIME.revision += 1


def ingest_fax_frame(frame, source_node_id, now_ms):
    """Publish a WEFAX image only after a complete source-attributed RP13 transfer."""
    if FAX_BRIDGE is None or FAX_COLLECTOR is None:
        return None
    from stateless_fax_bridge import FaxTransferError
    try:
        transfer = FAX_COLLECTOR.ingest_frame(frame, source_node_id=source_node_id, now_ms=now_ms)
        if transfer is None:
            return None
        manifest = FAX_BRIDGE.receive_and_publish(
            transfer=transfer,
            resource_path=f"fax/node-{transfer.sender_node_id}/latest.bin",
            now_ms=now_ms,
        )
        record_resource_manifest(manifest, transfer.sender_node_id)
        print("LWEB FAX PUBLISHED", manifest.canonical_name, manifest.cid)
        return manifest
    except (FaxTransferError, ValueError) as exc:
        print("LWEB FAX DROP", exc)
        return None


async def publish_topology():
    if RUNTIME is None:
        return
    try:
        publish_topology_resource()
    except Exception as exc:
        print("LWEB TOPOLOGY RESOURCE ERROR", exc)
    payload = json.dumps(RUNTIME.snapshot(), separators=(",", ":"), sort_keys=True)
    for queue in tuple(TOPOLOGY_CLIENTS):
        if queue.full():
            try:
                queue.get_nowait()
            except asyncio.QueueEmpty:
                pass
        try:
            queue.put_nowait(payload)
        except asyncio.QueueFull:
            pass


class CDFProtocol(asyncio.DatagramProtocol):
    """Receive fragmented CDF objects and publish completed objects to LWeb."""

    def datagram_received(self, data, addr):
        if CDF_BRIDGE is None or RUNTIME is None:
            return
        try:
            receipt = CDF_BRIDGE.ingest(bytes(data), now_s=int(time.time()))
        except (ValueError, BufferError) as exc:
            print("CDF DROP", addr, exc)
            return
        if receipt is None:
            return
        source_id = f"cdf-source:{receipt.source_id}"
        RUNTIME.nodes[source_id] = {
            "id": source_id, "label": f"CDF source {receipt.source_id}",
            "kind": "cdf-source", "source": "chirp-data-frame",
            "source_record_id": str(receipt.source_id),
            "evidence": "received", "memory": "operational",
            "trust": "transport-unverified", "availability": "object-received",
            "transports": ["udp"], "authorization": "not-authorized",
            "metadata": {"sequence": receipt.sequence, "kind": receipt.kind,
                         "verification": receipt.verification},
        }
        record_resource_manifest(receipt.manifest)
        resource_id = f"resource:{receipt.manifest.rid}"
        link_id = f"cdf-resource:{receipt.source_id}:{receipt.sequence}"
        RUNTIME.links[link_id] = {
            "id": link_id, "from": source_id, "to": resource_id,
            "kind": "cdf-resource-publication", "source": "chirp-data-frame",
            "evidence": "received", "transport": "udp",
            "authorization": "not-authorized",
            "metadata": {"verification": receipt.verification},
        }
        RUNTIME.revision += 1
        print("LWEB CDF OBJECT PUBLISHED", receipt.manifest.canonical_name,
              receipt.manifest.cid)
        asyncio.create_task(publish_topology())


class UDPProtocol(asyncio.DatagramProtocol):
    def datagram_received(self, data, addr):
        if not valid(data):
            print("UDP DROP", addr, "invalid v1 frame")
            return
        decoded = decode_packet(data)
        if RUNTIME is not None:
            explicit_id = decoded.get("node_id")
            is_serial_ingress = addr == SERIAL_SOURCE_ADDR
            if is_serial_ingress:
                if SERIAL_PEER_ID is not None and explicit_id is not None and explicit_id != SERIAL_PEER_ID:
                    print("UDP DROP", addr, "serial peer ID does not match configured peer")
                    return
                peer_id = explicit_id if explicit_id is not None else SERIAL_PEER_ID
            else:
                peer_id = explicit_id if explicit_id is not None else PEER_IDS.get(addr)
            peer_context = {"node_id": peer_id} if peer_id is not None else None
            now_ms = int(asyncio.get_running_loop().time() * 1000)
            result = RUNTIME.process_frame(
                data, now_ms=now_ms, peer_context=peer_context
            )
            if result.engine_result.accepted:
                if not is_serial_ingress and decoded["opcode"] == 0x01 and explicit_id is not None:
                    if addr not in AMBIGUOUS_PEERS:
                        existing = PEER_IDS.get(addr)
                        if addr not in PEER_IDS:
                            PEER_IDS[addr] = explicit_id
                        elif existing != explicit_id:
                            PEER_IDS.pop(addr, None)
                            AMBIGUOUS_PEERS.add(addr)
                            print("UDP PEER CONTEXT AMBIGUOUS", addr, "multiple RP13 HELLO identities; no-ID frames will be rejected")
                outcome = result.engine_result.outcome
                if outcome is not None and outcome.node_id is not None:
                    node = RUNTIME.nodes.get(f"rp13:{outcome.node_id}")
                    if node is not None:
                        transports = set(node.get("transports") or [])
                        ingress_transport = SERIAL_INGRESS_TRANSPORT if is_serial_ingress else INGRESS_TRANSPORT
                        transports.add(ingress_transport)
                        node["transports"] = sorted(transports)
                        node["transport_provenance"] = "explicit-host-ingress-configuration"
                if outcome is not None and outcome.opcode in (0x21, 0x23):
                    RUNTIME.resolve_resource(result.engine_result, now_s=int(time.time()))
                if outcome is not None and outcome.opcode in (0x01, 0x12):
                    # FAX_DELTA carries no node ID; use the admitted UDP peer context.
                    ingest_fax_frame(data[:FRAME_SIZE] if len(data) == MNP_FRAME_SIZE else data, peer_id, now_ms=int(time.time() * 1000))
                asyncio.create_task(publish_topology())
        print("UDP RX", addr, "opcode=0x%02x" % data[0])
        asyncio.create_task(fanout(data))


def lora_frame_received(frame, source_node_id, address):
    """Feed a validated link DATA payload into the canonical RP13 runtime."""
    if RUNTIME is not None:
        now_ms = int(asyncio.get_running_loop().time() * 1000)
        result = RUNTIME.process_frame(frame, now_ms=now_ms,
                                       peer_context={"node_id": source_node_id})
        if result.engine_result.accepted:
            outcome = result.engine_result.outcome
            if outcome is not None and outcome.node_id is not None:
                node = RUNTIME.nodes.get(f"rp13:{outcome.node_id}")
                if node is not None:
                    transports = set(node.get("transports") or [])
                    transports.add("rf")
                    node["transports"] = sorted(transports)
                    node["transport_provenance"] = "lora-link-envelope-source-id"
            if outcome is not None and outcome.opcode in (0x21, 0x23):
                RUNTIME.resolve_resource(result.engine_result, now_s=int(time.time()))
            if outcome is not None and outcome.opcode in (0x01, 0x12):
                # FAX_DELTA has no sender ID in its RP13 payload; preserve the
                # authenticated link-envelope source attribution for row frames.
                ingest_fax_frame(frame[:FRAME_SIZE] if len(frame) == MNP_FRAME_SIZE else frame, source_node_id, now_ms=int(time.time() * 1000))
            asyncio.create_task(publish_topology())
    asyncio.create_task(fanout(frame))


async def lora_retry_loop():
    while True:
        await asyncio.sleep(0.25)
        if LORA_GATEWAY is not None:
            LORA_GATEWAY.retry_due()


async def ws_handler(ws):
    CLIENTS.add(ws)
    print("RP13 binary WebSocket client joined")
    try:
        async for msg in ws:
            if not isinstance(msg, bytes) or not valid(msg):
                print("WS DROP: expected valid 13-byte RP13 base frame or 14-byte RP13+MNP packet")
                continue
            UDP_TRANSPORT.sendto(msg, (UDP_HOST, UDP_PORT))
            if LORA_GATEWAY is None:
                await fanout_status({
                    "type": "lora_unavailable",
                    "reason": "LoRa gateway is disabled on this host",
                })
                continue
            peers = tuple(LORA_GATEWAY.known_peers)
            if not peers:
                await fanout_status({
                    "type": "lora_no_peers",
                    "reason": "No radio peer has been discovered by this gateway",
                })
                continue
            for peer_id in peers:
                try:
                    depth = LORA_GATEWAY.queue_frame(peer_id, msg)
                    await fanout_status({
                        "type": "lora_queued", "destination": peer_id,
                        "queue_depth": depth,
                    })
                except (KeyError, RuntimeError, ValueError, BufferError) as exc:
                    await fanout_status({
                        "type": "lora_queue_rejected", "destination": peer_id,
                        "reason": str(exc),
                    })
    finally:
        CLIENTS.discard(ws)
        print("RP13 binary WebSocket client left")


async def status_ws_handler(ws):
    """Separate JSON status channel; the RP13 binary WebSocket stays binary-only."""
    STATUS_CLIENTS.add(ws)
    try:
        await ws.send(json.dumps({"type": "status_ready"}))
        async for _message in ws:
            pass
    finally:
        STATUS_CLIENTS.discard(ws)


async def topology_ws_handler(ws):
    """Read-only snapshot stream for LWeb map and Canoe consumers."""
    queue = asyncio.Queue(maxsize=1)
    TOPOLOGY_CLIENTS.add(queue)

    async def send_updates():
        while True:
            await ws.send(await queue.get())

    sender_task = None
    closed_task = None
    try:
        if RUNTIME is not None:
            await ws.send(json.dumps(
                RUNTIME.snapshot(), separators=(",", ":"), sort_keys=True
            ))
        else:
            await ws.send(json.dumps({
                "schema_version": 1, "revision": 0,
                "nodes": [], "links": [], "observations": [],
                "status": "host-runtime-not-configured"
            }))
        sender_task = asyncio.create_task(send_updates())
        closed_task = asyncio.create_task(ws.wait_closed())
        done, _pending = await asyncio.wait(
            (sender_task, closed_task),
            return_when=asyncio.FIRST_COMPLETED,
        )
        if sender_task in done:
            # Surface send failures rather than silently abandoning a client.
            sender_task.result()
    finally:
        for task in (sender_task, closed_task):
            if task is not None and not task.done():
                task.cancel()
        if sender_task is not None or closed_task is not None:
            await asyncio.gather(
                *(task for task in (sender_task, closed_task) if task is not None),
                return_exceptions=True,
            )
        TOPOLOGY_CLIENTS.discard(queue)


def create_runtime(args):
    """Build the topology adapter over the canonical RP13 and Resource engines."""
    if not args.anchors:
        return None
    from rp13_engine import UnifiedRP13Engine
    from lweb_resource_engine import LWebResourceEngine
    from lweb_resource_library import LWebResourceLibrary
    from lweb_map_runtime import LWebMapRuntime

    global RESOURCE_LIBRARY, FAX_BRIDGE, FAX_COLLECTOR, CDF_BRIDGE, GRAPH_RUNTIME, GRAPHQL_SCHEMA
    anchors = Path(args.anchors).read_bytes()
    rp13 = UnifiedRP13Engine(anchors)
    RESOURCE_LIBRARY = LWebResourceLibrary(args.resource_store)
    resources = LWebResourceEngine(library=RESOURCE_LIBRARY)
    if args.topology_config:
        config = json.loads(Path(args.topology_config).read_text(encoding="utf-8"))
        for item in config.get("templates", []):
            rp13.register_template(
                int(item["template_id"]),
                slots={int(x) for x in item.get("slots", [])},
                actions={int(x) for x in item.get("actions", [])},
            )
        for item in config.get("namespaces", []):
            resources.register_namespace(
                str(item["authority"]),
                allow_unsigned=bool(item.get("allow_unsigned", False)),
            )
        for item in config.get("slot_bindings", []):
            resources.bind_rp13_slot(
                int(item["node_id"]), int(item["page_id"]),
                int(item["slot_id"]), str(item["name"]),
            )
    if "system" not in resources.namespaces:
        resources.register_namespace("system", allow_unsigned=True)
    runtime = LWebMapRuntime(rp13, resources)
    # Graph is an in-process service over this exact map/resource runtime.
    # No second RP13 engine, topology store, or daemon is created.
    from lweb_graph.runtime import LWebGraphRuntime
    GRAPH_RUNTIME = LWebGraphRuntime(runtime)
    global GRAPH_IDENTITY_VERIFIER
    if getattr(args, "graph_identity_config", None):
        from lweb_graph.identity_host import load_graph_identity_verifier
        GRAPH_IDENTITY_VERIFIER = load_graph_identity_verifier(args.graph_identity_config)
        GRAPH_RUNTIME.validate_event = GRAPH_IDENTITY_VERIFIER
        print("LWeb Graph publisher admission: owner trust configured; fail-closed verifier active.")
    else:
        GRAPH_IDENTITY_VERIFIER = None
        GRAPH_RUNTIME.validate_event = None
        print("LWeb Graph publisher admission: CLOSED (no --graph-identity-config).")
    try:
        from lweb_graph.graphql import build_graphql_schema
        GRAPHQL_SCHEMA = build_graphql_schema(GRAPH_RUNTIME)
        print("LWeb GraphQL schema attached to RP13 host runtime.")
    except RuntimeError as exc:
        GRAPHQL_SCHEMA = None
        print("LWeb GraphQL executor disabled:", exc)
    from stateless_fax_bridge import StatelessFaxResourceBridge, FaxTransferCollector
    FAX_BRIDGE = StatelessFaxResourceBridge(runtime, namespace_authority="system", publisher_id="rp13-host")
    FAX_COLLECTOR = FaxTransferCollector()
    from chirp_data_resource_bridge import CDFResourceBridge
    CDF_BRIDGE = CDFResourceBridge(
        resources, namespace_authority="system", publisher_id="cdf-ingress",
        local_node_id=args.cdf_node_id if hasattr(args, "cdf_node_id") else 1,
    )
    return runtime


async def start_graph_gossipsub(args, loop):
    """Start the real py-libp2p Graph transport when explicitly provisioned."""
    global GRAPH_RUNTIME
    gossip_values = (
        args.graph_gossip_key, args.graph_gossip_topics,
        args.graph_gossip_peer, args.graph_gossip_trusted_peer,
        args.graph_gossip_advertise,
    )
    if not any(gossip_values):
        return None
    if GRAPH_RUNTIME is None or GRAPH_IDENTITY_VERIFIER is None:
        raise RuntimeError("Graph GossipSub requires --anchors and --graph-identity-config")
    if not args.graph_gossip_key or not args.graph_gossip_topics:
        raise ValueError("Graph GossipSub requires a persistent key and at least one subscribed topic")
    if not args.graph_gossip_trusted_peer:
        raise ValueError("Graph GossipSub requires explicit --graph-gossip-trusted-peer IDs")
    if not all((args.graph_identity_tls_cert, args.graph_identity_tls_key,
                args.graph_identity_client_ca, args.graph_identity_client_map)):
        raise ValueError("Graph GossipSub requires the authenticated mTLS publisher ingress to be configured")
    from lweb_graph.federation import FederatedGraphEventValidator
    from lweb_graph.libp2p_service import Libp2pGossipSubService, load_libp2p_seed
    topics = []
    for value in args.graph_gossip_topics:
        if "/" not in value:
            raise ValueError("Graph topics must use namespace/name form")
        namespace, name = value.split("/", 1)
        if not namespace or not name:
            raise ValueError("Graph topics must use namespace/name form")
        topics.append({"namespace": namespace, "name": name})
    trusted = set(args.graph_gossip_trusted_peer)
    if len(trusted) != len(args.graph_gossip_trusted_peer):
        raise ValueError("duplicate --graph-gossip-trusted-peer IDs are not allowed")
    for address in args.graph_gossip_peer:
        if "/p2p/" not in address:
            raise ValueError("bootstrap multiaddrs must include /p2p/<peer-id>")
        peer_id = address.rsplit("/p2p/", 1)[1].split("/", 1)[0]
        if peer_id not in trusted:
            raise ValueError("every bootstrap peer must also be owner-approved with --graph-gossip-trusted-peer")
    validator = FederatedGraphEventValidator(
        GRAPH_IDENTITY_VERIFIER, trusted_peer_ids=trusted
    )

    async def receive_remote(event, peer_id):
        await GRAPH_RUNTIME.publish_remote(
            event, peer_id=peer_id, validator=validator.validate_runtime_event
        )

    service = Libp2pGossipSubService(
        seed=load_libp2p_seed(args.graph_gossip_key),
        listen_host=args.graph_gossip_host,
        listen_port=args.graph_gossip_port,
        peer_addresses=args.graph_gossip_peer,
        announce_addresses=args.graph_gossip_advertise,
        topics=topics,
        validate_event=validator,
        on_event=receive_remote,
    )
    await service.start()
    GRAPH_RUNTIME.transport = service
    print("LWeb Graph GossipSub active | peer=%s | listen=%s | topics=%d | trusted-peers=%d"
          % (service.peer_id, ", ".join(service.listen_addresses),
             len(topics), len(trusted)))
    return service


def start_reticulum(args, loop):
    """Optionally attach the existing Reticulum resource adapter to this host."""
    global RETICULUM_INSTANCE, RETICULUM_ADAPTER
    if not args.reticulum_config_dir:
        return None
    if RUNTIME is None:
        raise RuntimeError("Reticulum resource transport requires --anchors and the LWeb runtime")
    if not args.reticulum_identity:
        raise ValueError("--reticulum-identity is required with --reticulum-config-dir")

    import RNS
    from lweb_reticulum_adapter import LWebReticulumAdapter

    RETICULUM_INSTANCE = RNS.Reticulum(configdir=args.reticulum_config_dir)
    identity = RNS.Identity.from_file(args.reticulum_identity)
    if identity is None:
        raise RuntimeError("could not load the persistent Reticulum identity")

    trusted_peers = {}
    if args.reticulum_trusted_peers:
        peer_data = json.loads(Path(args.reticulum_trusted_peers).read_text(encoding="utf-8"))
        if not isinstance(peer_data, dict):
            raise ValueError("Reticulum trusted-peers file must be a JSON object")
        for identity_hex, publisher_id in peer_data.items():
            try:
                peer_hash = bytes.fromhex(identity_hex)
            except (TypeError, ValueError) as exc:
                raise ValueError("trusted Reticulum identity keys must be hex strings") from exc
            trusted_peers[peer_hash] = str(publisher_id)

    def received(receipt):
        def apply_receipt():
            record_reticulum_resource(receipt)
            asyncio.create_task(publish_topology())
        loop.call_soon_threadsafe(apply_receipt)

    def established(link):
        def export_topology():
            try:
                record_reticulum_peer(link)
                # The topology is itself an ordinary persistent LWeb resource.
                # Publish the latest graph before opportunistically exchanging it.
                publish_topology_resource()
                RETICULUM_ADAPTER.send_resource(
                    link, "lweb://system/topology/current.json"
                )
                print("RETICULUM LWEB TOPOLOGY EXCHANGE STARTED")
                asyncio.create_task(publish_topology())
            except Exception as exc:
                print("RETICULUM RESOURCE EXPORT SKIPPED", exc)
        loop.call_soon_threadsafe(export_topology)

    RETICULUM_ADAPTER = LWebReticulumAdapter(
        RUNTIME.resource_engine,
        namespace_authority=args.reticulum_namespace,
        publisher_id=args.reticulum_publisher_id,
        identity=identity,
        trusted_peers=trusted_peers,
        rns=RNS,
        on_receive=received,
        on_link=established,
    )
    RETICULUM_ADAPTER.start(announce=not args.reticulum_no_announce)
    if args.reticulum_destination:
        destination_hash = bytes.fromhex(args.reticulum_destination)
        RETICULUM_ADAPTER.connect(destination_hash)
    print(
        "LWeb Reticulum resource transport active | namespace=%s | trusted peers=%d"
        % (args.reticulum_namespace, len(trusted_peers))
    )
    return RETICULUM_ADAPTER


async def main(args):
    global UDP_TRANSPORT, UDP_HOST, UDP_PORT, RUNTIME, GRAPH_RUNTIME, INGRESS_TRANSPORT, SERIAL_SOURCE_ADDR, SERIAL_PEER_ID, SERIAL_INGRESS_TRANSPORT, LORA_GATEWAY, LORA_RETRY_TASK
    loop = asyncio.get_running_loop()
    stop_event = asyncio.Event()
    sigterm_handler_installed = False
    try:
        loop.add_signal_handler(signal.SIGTERM, stop_event.set)
        sigterm_handler_installed = True
    except (NotImplementedError, RuntimeError):
        # Proactor loops and non-main-thread event loops do not support this API.
        # The Linux systemd deployment uses the POSIX path above.
        pass
    transport = None
    cdf_transport = None
    lora_transport = None
    try:
        UDP_HOST = args.udp_host
        UDP_PORT = args.udp_port
        INGRESS_TRANSPORT = args.ingress_transport
        SERIAL_SOURCE_ADDR = (args.serial_source_host, args.serial_source_port)
        SERIAL_PEER_ID = args.serial_peer_id
        SERIAL_INGRESS_TRANSPORT = args.serial_ingress_transport
        RUNTIME = create_runtime(args)
        gossip_configured = any((
            args.graph_gossip_key, args.graph_gossip_topics,
            args.graph_gossip_peer, args.graph_gossip_trusted_peer,
            args.graph_gossip_advertise,
        ))
        if gossip_configured and GRAPH_RUNTIME is None:
            raise RuntimeError("Graph GossipSub requires --anchors and the live Graph runtime")
        transport, _ = await loop.create_datagram_endpoint(
            UDPProtocol, local_addr=(args.udp_host, args.udp_port)
        )
        UDP_TRANSPORT = transport
        if args.cdf_port > 0 and RUNTIME is not None:
            cdf_transport, _ = await loop.create_datagram_endpoint(
                CDFProtocol, local_addr=(args.cdf_host, args.cdf_port)
            )
            print("LWeb CDF object ingress: UDP %s:%d" % (args.cdf_host, args.cdf_port))
        else:
            cdf_transport = None
        if args.lora_link_port > 0:
            LORA_GATEWAY = LoRaLinkGateway(
                args.lora_node_id, lora_frame_received,
                on_ack=lora_ack_received, on_failure=lora_frame_failed,
            )
            lora_transport, _ = await loop.create_datagram_endpoint(
                lambda: LORA_GATEWAY, local_addr=(args.lora_link_host, args.lora_link_port)
            )
            LORA_RETRY_TASK = asyncio.create_task(lora_retry_loop())
            print("RP13 LoRa link envelope: UDP %s:%d | local node %d" %
                  (args.lora_link_host, args.lora_link_port, args.lora_node_id))
        else:
            lora_transport = None
        print(
            "RP13 binary bus: UDP %s:%d | WS %s:%d"
            % (args.udp_host, args.udp_port, args.ws_host, args.ws_port)
        )
        if RUNTIME is not None:
            publish_topology_resource()
            start_reticulum(args, loop)
            print(
                "LWeb topology feed: WS %s:%d (read-only JSON snapshots)"
                % (args.topology_host, args.topology_port)
            )
        else:
            print("LWeb topology feed disabled; pass --anchors to enable it.")
        print("RP13 wire: 13-byte base frame or 14-byte RP13+MNP packet per message; plaintext prototype.")
        identity_ws = None
        identity_tls = None
        tls_values = (args.graph_identity_tls_cert, args.graph_identity_tls_key,
                      args.graph_identity_client_ca, args.graph_identity_client_map)
        if any(tls_values):
            if not all(tls_values):
                raise ValueError("mTLS Graph ingress requires server cert, server key, client CA, and client map")
            if GRAPH_RUNTIME is None or GRAPH_IDENTITY_VERIFIER is None:
                raise RuntimeError("mTLS Graph ingress requires --anchors and --graph-identity-config")
            from lweb_graph.identity_transport import (
                build_mtls_server_context, load_client_certificate_map,
                make_identity_ws_handler,
            )
            identity_tls = build_mtls_server_context(
                certificate=args.graph_identity_tls_cert,
                private_key=args.graph_identity_tls_key,
                client_ca=args.graph_identity_client_ca,
            )
            certificate_map = load_client_certificate_map(args.graph_identity_client_map)
            identity_ws = make_identity_ws_handler(
                GRAPH_RUNTIME, GRAPH_IDENTITY_VERIFIER, certificate_map
            )
            print("LWeb Graph publisher ingress: mTLS required; owner certificate map loaded.")

        # GossipSub is independent of the optional mTLS publisher listener.
        if GRAPH_RUNTIME is not None:
            await start_graph_gossipsub(args, loop)
        async with websockets.serve(
            ws_handler, args.ws_host, args.ws_port, max_size=1024
        ):
            async with websockets.serve(
                status_ws_handler, args.ws_host, args.status_port, max_size=1024
            ):
                async with AsyncExitStack() as stack:
                    if identity_ws is not None:
                        await stack.enter_async_context(websockets.serve(
                            identity_ws, args.graph_identity_host,
                            args.graph_identity_port, ssl=identity_tls,
                            max_size=1_500_000,
                        ))
                    if RUNTIME is not None:
                        await stack.enter_async_context(websockets.serve(
                            topology_ws_handler, args.topology_host,
                            args.topology_port, max_size=1_048_576
                        ))
                    if sigterm_handler_installed:
                        await stop_event.wait()
                    else:
                        await asyncio.Future()
    finally:
        if sigterm_handler_installed:
            loop.remove_signal_handler(signal.SIGTERM)
        try:
            if LORA_RETRY_TASK is not None:
                LORA_RETRY_TASK.cancel()
                try:
                    await LORA_RETRY_TASK
                except asyncio.CancelledError:
                    pass
        finally:
            try:
                if lora_transport is not None:
                    lora_transport.close()
            finally:
                try:
                    if cdf_transport is not None:
                        cdf_transport.close()
                finally:
                    try:
                        if transport is not None:
                            transport.close()
                    finally:
                        try:
                            if GRAPH_RUNTIME is not None:
                                await GRAPH_RUNTIME.close()
                        finally:
                            if RESOURCE_LIBRARY is not None:
                                RESOURCE_LIBRARY.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--ws-port", type=int, default=8765)
    parser.add_argument("--status-port", type=int, default=8767,
                        help="separate JSON link-status WebSocket; binary RP13 socket stays unchanged")
    parser.add_argument("--ws-host", default="127.0.0.1")
    parser.add_argument("--udp-host", default="127.0.0.1")
    parser.add_argument("--udp-port", type=int, default=9150,
                        help="RP13 UDP ingress port")
    parser.add_argument("--anchors", help="canonical anchors.bin; enables live topology")
    parser.add_argument("--topology-config", help="trusted local JSON for templates and resource slot bindings")
    parser.add_argument("--graph-identity-config", help="owner-provisioned L-Web Graph identity trust bundle (public trust data only)")
    parser.add_argument("--graph-identity-tls-cert", help="mTLS publisher endpoint server certificate PEM")
    parser.add_argument("--graph-identity-tls-key", help="mTLS publisher endpoint server private key PEM (owner-provisioned)")
    parser.add_argument("--graph-identity-client-ca", help="CA bundle used to verify publisher client certificates")
    parser.add_argument("--graph-identity-client-map", help="owner-provisioned JSON map of client certificate SHA-256 fingerprints to participant PIDs")
    parser.add_argument("--graph-identity-host", default="127.0.0.1")
    parser.add_argument("--graph-identity-port", type=int, default=8768)
    parser.add_argument("--graph-gossip-key", help="owner-provisioned raw 32-byte persistent libp2p secp256k1 seed file (mode 0600)")
    parser.add_argument("--graph-gossip-host", default="127.0.0.1")
    parser.add_argument("--graph-gossip-port", type=int, default=4001)
    parser.add_argument("--graph-gossip-peer", action="append", default=[], help="bootstrap libp2p multiaddr including /p2p/<peer-id>; repeatable")
    parser.add_argument("--graph-gossip-advertise", action="append", default=[], help="externally reachable listen multiaddr without /p2p; repeatable")
    parser.add_argument("--graph-gossip-trusted-peer", action="append", default=[], help="owner-approved libp2p peer ID; repeatable")
    parser.add_argument("--graph-gossip-topic", dest="graph_gossip_topics", action="append", default=[], help="subscribed Graph topic namespace/name; repeatable")
    parser.add_argument("--resource-store", default=".lweb-resource-store",
                        help="persistent local SQLite/content-addressed resource directory")
    parser.add_argument("--topology-host", default="127.0.0.1")
    parser.add_argument("--topology-port", type=int, default=8766)
    parser.add_argument("--cdf-host", default="127.0.0.1")
    parser.add_argument("--cdf-port", type=int, default=9153,
                        help="CDF fragmented-object UDP ingress; set 0 to disable")
    parser.add_argument("--cdf-node-id", type=int, default=1,
                        help="local CDF destination node ID")
    parser.add_argument("--lora-link-host", default="127.0.0.1")
    parser.add_argument("--lora-link-port", type=int, default=9152,
                        help="software LoRa-envelope datagram ingress; set 0 to disable")
    parser.add_argument("--lora-node-id", type=int, default=1,
                        help="this host's RP13 LoRa link-layer node ID")
    parser.add_argument("--reticulum-config-dir", help="optional existing Reticulum config directory")
    parser.add_argument("--reticulum-identity", help="persistent Reticulum identity file")
    parser.add_argument("--reticulum-trusted-peers", help="JSON map of 16-byte identity-hash hex to allowed LWeb publisher ID")
    parser.add_argument("--reticulum-namespace", default="system")
    parser.add_argument("--reticulum-publisher-id", default="rp13-host")
    parser.add_argument("--reticulum-destination", help="optional 16-byte Reticulum destination hash to connect on startup")
    parser.add_argument("--reticulum-no-announce", action="store_true")
    parser.add_argument("--serial-source-host", default="127.0.0.1")
    parser.add_argument("--serial-source-port", type=int, default=9151)
    parser.add_argument("--serial-peer-id", type=int, help="fixed peer identity for a single-node serial RF link")
    parser.add_argument(
        "--serial-ingress-transport",
        choices=("rf", "wifi", "ethernet", "usb", "udp", "websocket", "internet"),
        default="rf",
        help="configured transport behind the serial bridge; defaults to rf",
    )
    parser.add_argument(
        "--ingress-transport",
        choices=("rf", "wifi", "ethernet", "usb", "udp", "websocket", "internet"),
        default="udp",
        help="explicitly configured transport behind the UDP ingress; defaults to udp",
    )
    asyncio.run(main(parser.parse_args()))
