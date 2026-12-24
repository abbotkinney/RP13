"""Thread-owned py-libp2p GossipSub service for the asyncio RP13 host.

py-libp2p runs on Trio; this bridge owns a dedicated Trio thread and exposes
async methods to the host's asyncio loop. It never substitutes an in-memory bus.
"""
from __future__ import annotations

import asyncio
import hashlib
import threading
from collections.abc import Callable
from pathlib import Path
import stat
from typing import Any

from .gossipsub import LWebGraphGossipSub


def graph_topic_name(topic_ref: dict[str, str]) -> str:
    namespace, name = topic_ref.get("namespace"), topic_ref.get("name")
    if not all(isinstance(x, str) and x for x in (namespace, name)):
        raise ValueError("Graph topic namespace and name are required")
    left = hashlib.sha256(namespace.encode("utf-8")).hexdigest()
    right = hashlib.sha256(name.encode("utf-8")).hexdigest()
    return f"lweb-graph-v1/{left}/{right}"


def load_libp2p_seed(path: str) -> bytes:
    source = Path(path)
    if source.is_symlink() or not source.is_file():
        raise ValueError("libp2p identity seed must be a regular non-symlink file")
    if stat.S_IMODE(source.stat().st_mode) & 0o077:
        raise ValueError("libp2p identity seed must not be accessible by group or others")
    seed = source.read_bytes()
    if len(seed) != 32:
        raise ValueError("libp2p identity seed must contain exactly 32 raw bytes")
    return seed


class Libp2pGossipSubService:
    """Real libp2p host + GossipSub, bridged into the RP13 asyncio runtime."""

    def __init__(self, *, seed: bytes, listen_host: str, listen_port: int,
                 peer_addresses=(), announce_addresses=(), topics=(), validate_event: Callable,
                 on_event: Callable):
        if not isinstance(seed, bytes) or len(seed) != 32:
            raise ValueError("a 32-byte persistent libp2p seed is required")
        if not 0 <= listen_port <= 65535:
            raise ValueError("invalid libp2p listen port")
        if not callable(validate_event) or not callable(on_event):
            raise TypeError("remote validator and event handler are required")
        self.seed = seed
        self.listen_host = listen_host
        self.listen_port = listen_port
        self.peer_addresses = tuple(peer_addresses)
        self.announce_addresses = tuple(announce_addresses)
        self.topics = tuple(dict.fromkeys(tuple(sorted(t.items())) for t in topics))
        self.validate_event = validate_event
        self.on_event = on_event
        self.peer_id: str | None = None
        self.listen_addresses: tuple[str, ...] = ()
        self._async_loop = None
        self._thread = None
        self._ready = threading.Event()
        self._stopped = threading.Event()
        self._failure: BaseException | None = None
        self._token = None
        self._stop_event = None
        self._nursery = None
        self._adapter = None
        self._subscriptions = {}

    async def start(self, *, timeout: float = 60.0):
        if self._thread is not None:
            raise RuntimeError("GossipSub service has already been started")
        self._async_loop = asyncio.get_running_loop()
        self._thread = threading.Thread(target=self._thread_main,
                                        name="lweb-graph-libp2p", daemon=True)
        self._thread.start()
        ready = await asyncio.to_thread(self._ready.wait, timeout)
        if not ready:
            if self._token is not None and self._stop_event is not None and not self._stopped.is_set():
                import trio
                await asyncio.to_thread(
                    trio.from_thread.run_sync, self._stop_event.set,
                    trio_token=self._token,
                )
                await asyncio.to_thread(self._thread.join, 15)
            raise TimeoutError("libp2p GossipSub service did not become ready")
        if self._failure is not None:
            raise RuntimeError("libp2p GossipSub startup failed") from self._failure
        return self

    def _thread_main(self):
        try:
            import trio
            trio.run(self._serve)
        except BaseException as exc:
            self._failure = exc
        finally:
            self._stopped.set()
            self._ready.set()

    async def _serve(self):
        import trio
        from multiaddr import Multiaddr
        from libp2p import new_host
        from libp2p.crypto.secp256k1 import create_new_key_pair
        from libp2p.peer.peerinfo import info_from_p2p_addr
        from libp2p.pubsub.pubsub import ContentAddressedMessageIDGenerator, Pubsub
        from libp2p.tools.anyio_service import background_trio_service
        from .gossipsub import create_gossipsub_router

        key_pair = create_new_key_pair(self.seed)
        host = new_host(key_pair=key_pair)
        router = create_gossipsub_router()
        pubsub = Pubsub(
            host, router,
            msg_id_constructor=ContentAddressedMessageIDGenerator(),
            max_inbound_rpc_size=1_500_000,
            allowed_topics={graph_topic_name(dict(items)) for items in self.topics},
        )
        listen = Multiaddr(f"/ip4/{self.listen_host}/tcp/{self.listen_port}")
        async with host.run(listen_addrs=[listen]):
            async with trio.open_nursery() as nursery:
                self._nursery = nursery
                async with background_trio_service(pubsub):
                    async with background_trio_service(router):
                        await pubsub.wait_until_ready()
                        self._token = trio.lowlevel.current_trio_token()
                        self._stop_event = trio.Event()
                        self._adapter = LWebGraphGossipSub(
                            pubsub, topic_name=graph_topic_name,
                            validate_event=self._validate_remote,
                            validate_local_event=self.validate_event,
                        )
                        with trio.fail_after(10):
                            while not host.get_addrs():
                                await trio.sleep(0.05)
                        self.peer_id = host.get_id().to_string()
                        announce = self.announce_addresses or tuple(
                            str(address) for address in host.get_addrs()
                        )
                        normalized_announce = []
                        for address in announce:
                            parsed = Multiaddr(address)
                            rendered = str(parsed)
                            if "/p2p/" in rendered:
                                raise ValueError("announce addresses must omit the /p2p component")
                            normalized_announce.append(f"{rendered}/p2p/{self.peer_id}")
                        self.listen_addresses = tuple(normalized_announce)
                        for topic_items in self.topics:
                            topic = dict(topic_items)
                            await self._subscribe(topic)
                        for address in self.peer_addresses:
                            info = info_from_p2p_addr(Multiaddr(address))
                            await host.connect(info)
                            await pubsub.wait_for_peer(info.peer_id, timeout=15.0)
                            for topic_items in self.topics:
                                await pubsub.wait_for_mesh(
                                    info.peer_id,
                                    graph_topic_name(dict(topic_items)),
                                    timeout=15.0,
                                )
                        self._ready.set()
                        await self._stop_event.wait()
                nursery.cancel_scope.cancel()
        self._nursery = None

    def _validate_remote(self, topic_ref, event_bytes, peer_id):
        # A remote GossipSub message must always have a concrete authenticated
        # libp2p peer identity. Only local preflight uses the None sentinel.
        if peer_id is None:
            return False
        try:
            return self.validate_event(topic_ref, event_bytes, peer_id) is True
        except Exception:
            return False

    async def _subscribe(self, topic_ref):
        key = graph_topic_name(topic_ref)
        if key in self._subscriptions:
            return self._subscriptions[key]
        subscription = await self._adapter.subscribe(topic_ref)
        self._subscriptions[key] = subscription
        self._nursery.start_soon(self._receive_loop, topic_ref, subscription)
        return subscription

    async def _receive_loop(self, topic_ref, subscription):
        import trio
        from .federation import decode_graph_envelope
        topic_name = graph_topic_name(topic_ref)
        while True:
            message = await subscription.get()
            topics = getattr(message, "topicIDs", ())
            raw = getattr(message, "data", None)
            peer_id = getattr(message, "from_id", None)
            if topic_name not in topics or not isinstance(raw, (bytes, bytearray, memoryview)):
                continue
            try:
                event, proof = decode_graph_envelope(bytes(raw))
                event["publisherProof"] = proof
                future = asyncio.run_coroutine_threadsafe(
                    self.on_event(event, peer_id), self._async_loop
                )
                await trio.to_thread.run_sync(future.result)
            except Exception:
                # Invalid messages are discarded. GossipSub's synchronous
                # validator has already rejected invalid/untrusted senders.
                continue

    async def _call_trio(self, async_fn, *args):
        import trio
        if self._token is None or self._stopped.is_set():
            raise RuntimeError("libp2p GossipSub service is not running")
        return await asyncio.to_thread(
            trio.from_thread.run, async_fn, *args, trio_token=self._token
        )

    def validate_local(self, topic_ref: dict[str, str], event_bytes: bytes) -> bool:
        """Preflight a local envelope before the Graph runtime commits it."""
        try:
            return self.validate_event(topic_ref, event_bytes, None) is True
        except Exception:
            return False

    async def publish(self, topic_ref: dict[str, str], event_bytes: bytes):
        if not isinstance(event_bytes, bytes) or not event_bytes:
            raise TypeError("Graph federation payload must be non-empty bytes")
        return await self._call_trio(self._publish, topic_ref, event_bytes)

    async def _publish(self, topic_ref, event_bytes):
        key = graph_topic_name(topic_ref)
        if key not in self._subscriptions:
            raise RuntimeError("Graph topic is not subscribed on this node")
        return await self._adapter.publish(topic_ref, event_bytes)

    async def close(self):
        if self._thread is None:
            return
        if self._token is not None and not self._stopped.is_set():
            import trio
            await asyncio.to_thread(
                trio.from_thread.run_sync, self._stop_event.set,
                trio_token=self._token,
            )
        await asyncio.to_thread(self._thread.join, 15)
        if self._thread.is_alive():
            raise TimeoutError("libp2p GossipSub thread did not stop")
        if self._failure is not None:
            raise RuntimeError("libp2p GossipSub service failed") from self._failure
        self._thread = None
