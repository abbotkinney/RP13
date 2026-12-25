import asyncio
import socket
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import websockets

import rp13_codec as codec
from rp13_engine import UnifiedRP13Engine
from lora_link import ACK, PeerLink, decode as decode_link


def free_port():
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


class LWebBusIntegrationTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.temp = tempfile.TemporaryDirectory()
        root = Path(__file__).resolve().parents[1]
        self.anchors_path = Path(self.temp.name) / "anchors.bin"
        anchors = codec.pack_anchor(339872400, -1184491600)
        self.anchors_path.write_bytes(anchors)
        self.anchor_hash = UnifiedRP13Engine(anchors).anchor_hash
        self.ws_port = free_port()
        self.topology_port = free_port()
        self.udp_port = free_port()
        self.serial_port = free_port()
        self.lora_port = free_port()
        self.resource_store = Path(self.temp.name) / "resource-store"
        self.serial_udp = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.lora_udp = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.lora_udp.bind(("127.0.0.1", 0))
        self.lora_udp.settimeout(3)
        self.serial_udp.bind(("127.0.0.1", self.serial_port))
        self.process = subprocess.Popen(
            [
                sys.executable, str(root / "lweb13_bus.py"),
                "--anchors", str(self.anchors_path),
                "--serial-peer-id", "8",
                "--ws-port", str(self.ws_port),
                "--udp-port", str(self.udp_port),
                "--serial-source-port", str(self.serial_port),
                "--topology-port", str(self.topology_port),
                "--resource-store", str(self.resource_store),
                "--lora-link-port", str(self.lora_port),
            ],
            cwd=root,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        self.binary = None
        self.topology = None
        binary_url = f"ws://127.0.0.1:{self.ws_port}"
        topology_url = f"ws://127.0.0.1:{self.topology_port}"
        last_error = None
        for _ in range(60):
            if self.process.poll() is not None:
                self.fail("RP13 bus host exited before opening its WebSocket listeners")
            try:
                self.topology = await websockets.connect(topology_url, open_timeout=0.5)
                self.binary = await websockets.connect(binary_url, max_size=1_048_576, open_timeout=0.5)
                break
            except Exception as exc:
                last_error = exc
                if self.topology is not None:
                    await self.topology.close()
                    self.topology = None
                await asyncio.sleep(0.1)
        else:
            self.fail(f"RP13 bus host did not become ready: {last_error}")
        initial = await asyncio.wait_for(self.topology.recv(), timeout=2)
        self.assertEqual(__import__("json").loads(initial)["nodes"], [])

    async def asyncTearDown(self):
        for socket_client in (self.binary, self.topology):
            if socket_client is not None:
                await socket_client.close()
        if hasattr(self, "serial_udp"):
            self.serial_udp.close()
        if hasattr(self, "lora_udp"):
            self.lora_udp.close()
        if self.process.poll() is None:
            self.process.terminate()
            try:
                self.process.wait(timeout=3)
            except subprocess.TimeoutExpired:
                self.process.kill()
                self.process.wait(timeout=3)
        self.temp.cleanup()

    async def _next_snapshot(self):
        for _ in range(5):
            value = __import__("json").loads(
                await asyncio.wait_for(self.topology.recv(), timeout=3)
            )
            if value.get("nodes"):
                return value
        self.fail("topology feed did not publish the admitted RP13 node")

    async def test_sigterm_runs_bus_shutdown_path(self):
        self.process.terminate()
        returncode = await asyncio.to_thread(self.process.wait, timeout=5)
        self.assertEqual(returncode, 0, "SIGTERM should complete graceful bus shutdown")

    async def test_binary_rp13_frame_updates_shared_topology_snapshot(self):
        hello = codec.pack_hello(7, 0x000F, self.anchor_hash, 1)
        await self.binary.send(hello)
        self.assertEqual(await asyncio.wait_for(self.binary.recv(), timeout=3), hello)
        snapshot = await self._next_snapshot()
        node = next(item for item in snapshot["nodes"] if item["id"] == "rp13:7")
        self.assertEqual(node["authorization"], "not-authorized")
        self.assertEqual(node["transports"], ["udp"])
        self.assertEqual(node["capabilities_mask"], 0x000F)
        self.assertEqual(node["framebuffer"]["hex"], "00" * 600)

        # An admitted FAX-capable HELLO auto-installs the blank baseline.
        # The next 13-byte row delta can therefore be applied without a host
        # baseline-install call.
        fax_delta = codec.pack_fax_delta(0, b"\x80" + bytes(9))
        await self.binary.send(fax_delta)
        self.assertEqual(await asyncio.wait_for(self.binary.recv(), timeout=3), fax_delta)
        snapshot = await self._next_snapshot()
        node = next(item for item in snapshot["nodes"] if item["id"] == "rp13:7")
        self.assertEqual(node["framebuffer"]["hex"][:20], "80" + "00" * 9)

        keyframe = codec.pack_keyframe(7, 339872400, -1184491600, 2)
        await self.binary.send(keyframe)
        self.assertEqual(await asyncio.wait_for(self.binary.recv(), timeout=3), keyframe)
        snapshot = await self._next_snapshot()
        node = next(item for item in snapshot["nodes"] if item["id"] == "rp13:7")
        self.assertAlmostEqual(node["lat"], 33.98724)
        self.assertAlmostEqual(node["lon"], -118.44916)

        # The serial bridge uses a stable UDP source port. The configured
        # single-peer ID supplies context for TABLE_PTR, whose RP13 payload
        # deliberately contains no node ID.
        serial_hello = codec.pack_hello(8, 0x000F, self.anchor_hash, 1)
        self.serial_udp.sendto(serial_hello, ("127.0.0.1", self.udp_port))
        snapshot = await self._next_snapshot()
        serial_node = next(item for item in snapshot["nodes"] if item["id"] == "rp13:8")
        self.assertEqual(serial_node["transports"], ["rf"])
        previous_revision = snapshot["revision"]

        table_ptr = codec.pack_table_ptr(0, 0, 0, 2)
        self.serial_udp.sendto(table_ptr, ("127.0.0.1", self.udp_port))
        snapshot = await self._next_snapshot()
        self.assertGreater(snapshot["revision"], previous_revision)
        self.assertTrue(any(item["subject"] == "rp13:8" for item in snapshot["observations"]))


    async def test_lora_envelope_ack_routes_rp13_and_complete_fax_to_lweb_resource(self):
        sender = PeerLink(9)

        async def send_frame(frame):
            packet = sender.send(1, frame)
            await asyncio.to_thread(
                self.lora_udp.sendto, packet, ("127.0.0.1", self.lora_port)
            )
            ack, _ = await asyncio.to_thread(self.lora_udp.recvfrom, 255)
            self.assertEqual(decode_link(ack).kind, ACK)
            self.assertTrue(sender.acknowledge(ack))

        hello = codec.pack_hello(9, codec.CAP_FAX, self.anchor_hash, 1)
        await send_frame(hello)
        for row in range(60):
            await send_frame(codec.pack_fax_delta(row, bytes([row]) * 10))

        snapshot = None
        # The host streams each topology revision; the WebSocket may have
        # several pre-publication snapshots buffered while 61 frames are sent.
        # Drain until the resource appears instead of assuming a fixed backlog.
        for _ in range(100):
            snapshot = __import__("json").loads(
                await asyncio.wait_for(self.topology.recv(), timeout=3)
            )
            if any(
                node.get("kind") == "lweb-resource"
                and node.get("label") == "lweb://system/fax/node-9/latest.bin"
                for node in snapshot["nodes"]
            ):
                break
        resource = next(
            node for node in snapshot["nodes"] if node.get("kind") == "lweb-resource"
        )
        self.assertTrue(resource["label"].startswith("lweb://system/fax/node-9/"))
        self.assertEqual(resource["metadata"]["size"], 600)
        self.assertTrue(any(
            link["kind"] == "rp13-resource-publication"
            and link["from"] == "rp13:9"
            and link["to"] == resource["id"]
            for link in snapshot["links"]
        ))


if __name__ == "__main__":
    unittest.main()
