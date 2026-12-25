import base64
import hashlib
import http.client
import json
import os
import signal
import socket
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from types import SimpleNamespace

import rp13_codec as codec
import rp13_rpj
from lsi1 import decode_bytes_field
from phonecian_resource_signing import PhonecianResourceSigner


ROOT = Path(__file__).resolve().parents[1]


class LWebServerVerticalSliceTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.keys = {100: b"h" * 32, 10: b"p" * 32, 11: b"q" * 32}
        self.seed = b"r" * 32
        self.anchors_path = self.root / "anchors.bin"
        self.anchors_path.write_bytes(codec.pack_anchor(340000000, -1184000000))
        self.resource_root = self.root / "resources"
        self.port = None
        self.process = None
        self.conn = None
        self.start_server()

    def start_server(self, nozzle_off=False):
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            self.port = sock.getsockname()[1]
        env = os.environ.copy()
        env["PYTHONUNBUFFERED"] = "1"
        env["RPJ_KEYS_JSON"] = json.dumps(
            {str(node): key.hex() for node, key in self.keys.items()}
        )
        env["LWEB_RESOURCE_SIGNING_SEED_HEX"] = self.seed.hex()
        env["LWEB_SERVICE_CALLERS_JSON"] = json.dumps({"0xFF01": [10]})
        env["RLINK_GATEWAY_NODE_IDS_JSON"] = json.dumps({"gw1": 100})
        env["RLINK_GATEWAY_TOKEN_SHA256"] = json.dumps({
            "gw1": hashlib.sha256(b"test-token").hexdigest()
        })
        env["RLINK_DB_PATH"] = str(self.root / "rlink.sqlite3")
        args = [
            sys.executable,
            str(ROOT / "lweb_server.py"),
            "--anchors", str(self.anchors_path),
            "--host", "127.0.0.1",
            "--port", str(self.port),
            "--resource-root", str(self.resource_root),
            "--game-profile", str(ROOT / "game_profile_v1.json"),
        ]
        if nozzle_off:
            args.append("--nozzle-off")
        self.process = subprocess.Popen(
            args,
            cwd=ROOT,
            env=env,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.PIPE,
            text=True,
        )
        deadline = time.monotonic() + 10
        while time.monotonic() < deadline:
            if self.process.poll() is not None:
                _, stderr = self.process.communicate(timeout=1)
                self.fail(f"L-Web server exited during startup: {stderr}")
            try:
                with socket.create_connection(("127.0.0.1", self.port), timeout=0.2):
                    break
            except OSError:
                time.sleep(0.05)
        else:
            self.stop_server()
            self.fail("L-Web server did not begin listening within 10 seconds")
        self.conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=5)

    def stop_server(self):
        if self.conn is not None:
            self.conn.close()
            self.conn = None
        if self.process is not None:
            if self.process.poll() is None:
                self.process.send_signal(signal.SIGINT)
                try:
                    self.process.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    self.process.terminate()
                    self.process.wait(timeout=5)
            try:
                self.process.communicate(timeout=1)
            except subprocess.TimeoutExpired:
                self.process.kill()
                self.process.communicate()
            self.process = None

    def tearDown(self):
        self.stop_server()
        self.temp.cleanup()

    def post_frame(self, frame, node_id):
        now = int(time.time())
        envelope = rp13_rpj.sign_envelope(
            timestamp=now,
            node_id=node_id,
            frames=[frame],
            key=self.keys[node_id],
            expires_at=now + 120,
        )
        self.conn.request(
            "POST",
            "/v1/frames",
            body=json.dumps(envelope),
            headers={"Content-Type": "application/json"},
        )
        response = self.conn.getresponse()
        raw = response.read()
        return response.status, json.loads(raw) if raw else {}

    def get_health(self):
        self.conn.request("GET", "/v1/health")
        response = self.conn.getresponse()
        raw = response.read()
        self.assertEqual(response.status, 200)
        return json.loads(raw)

    def test_server_process_authenticates_anycast_and_returns_signed_resource_through_nozzle(self):
        open_frame = codec.pack_web_open(1, 250, 100, 0, 0, "gateway")
        self.assertEqual(len(open_frame), 13)
        status, opened = self.post_frame(open_frame, 100)
        self.assertEqual(status, 202)
        self.assertEqual(opened["results"][0]["r"], "APPLIED")

        action_frame = codec.pack_web_action(1, 1, 10, arg=b"\xff\x01games\x00")
        self.assertEqual(len(action_frame), 13)
        status, response = self.post_frame(action_frame, 10)
        self.assertEqual(status, 202)
        result = response["results"][0]
        self.assertEqual(result["r"], "APPLIED")
        self.assertEqual(result["service_result"]["status"], "OK")

        lsi_payload = base64.b64decode(result["service_result"]["payload_b64"])
        resource_json = json.loads(decode_bytes_field(lsi_payload, 8192))
        body = base64.b64decode(resource_json["body_b64"])
        self.assertEqual(resource_json["canonical_name"], "lweb://games/profile-v1.json")
        self.assertEqual(hashlib.sha256(body).hexdigest(), resource_json["cid"])
        self.assertEqual(body, (ROOT / "game_profile_v1.json").read_bytes())

        signature = base64.b64decode(resource_json["manifest_signature_b64"])
        manifest = SimpleNamespace(
            rid=resource_json["rid"],
            cid=resource_json["cid"],
            size=resource_json["size"],
            revision=resource_json["revision"],
            issued_at=0,
            expires_at=resource_json["lease_ticks"],
            publisher=resource_json["publisher"],
            dependencies=(),
            schema_id=None,
            schema_version=None,
            signature=signature,
        )
        self.assertTrue(PhonecianResourceSigner.verify_manifest(manifest))
        self.assertEqual(
            resource_json["signature_profile"],
            "PHONECIAN-OSCAR-RESOURCE-MANIFEST-V1",
        )

        health = self.get_health()
        nozzle = health["nozzle"]["identities"]
        self.assertEqual(nozzle["10"]["ingress_frames"], 1)
        self.assertEqual(nozzle["10"]["egress_frames"], 1)
        self.assertEqual(nozzle["100"]["ingress_frames"], 1)
        self.assertEqual(nozzle["100"]["egress_frames"], 1)
        self.assertTrue(health["nozzle"]["enabled"])
        self.assertEqual(health["resource_library"], "ready")
        self.assertIsNone(self.process.poll(), "server process must remain alive after the exchange")

    def test_rlink_collector_is_mounted_in_same_server_and_charges_verified_node(self):
        payload = {
            "gateway": {
                "gateway_id": "gw1",
                "transport": "reticulum-rnode",
                "label": "test-reticulum-gateway",
            },
            "nodes": [],
            "channels": [],
            "events": [],
            "observations": [],
        }
        raw = json.dumps(payload).encode("utf-8")
        self.conn.request(
            "POST",
            "/api/v1/gateways/gw1/events",
            body=raw,
            headers={
                "Content-Type": "application/json",
                "Authorization": "Bearer test-token",
            },
        )
        response = self.conn.getresponse()
        result = json.loads(response.read())
        self.assertEqual(response.status, 202)
        self.assertEqual(result["gateway_id"], "gw1")

        self.conn.request("GET", "/api/v1/snapshot")
        snapshot_response = self.conn.getresponse()
        snapshot = json.loads(snapshot_response.read())
        self.assertEqual(snapshot_response.status, 200)
        self.assertEqual(snapshot["gateways_online"], 1)

        health = self.get_health()
        nozzle = health["nozzle"]["identities"]
        self.assertEqual(nozzle["100"]["ingress_frames"], 1)
        self.assertEqual(nozzle["100"]["ingress_bytes"], len(raw))
        self.assertEqual(nozzle["100"]["egress_frames"], 1)
        self.assertIn("unauthenticated", nozzle)
        self.assertIsNone(self.process.poll())

    def test_service_dispatch_denies_unlisted_authenticated_caller(self):
        open_frame = codec.pack_web_open(1, 250, 100, 0, 0, "gateway")
        self.assertEqual(self.post_frame(open_frame, 100)[0], 202)
        action_frame = codec.pack_web_action(1, 1, 11, arg=b"\xff\x01games\x00")
        status, response = self.post_frame(action_frame, 11)
        self.assertEqual(status, 202)
        self.assertEqual(
            response["results"][0]["service_result"]["status"],
            "PERMISSION_DENIED",
        )

    def test_sigterm_runs_server_cleanup_path(self):
        self.process.send_signal(signal.SIGTERM)
        returncode = self.process.wait(timeout=5)
        self.assertEqual(returncode, 0, "SIGTERM should complete graceful server shutdown")

    def test_nozzle_master_off_switch_blocks_ingress_in_running_server_process(self):
        self.stop_server()
        self.start_server(nozzle_off=True)
        frame = codec.pack_hello(100, codec.CAP_WEB, 0, 1)
        status, response = self.post_frame(frame, 100)
        self.assertEqual(status, 429)
        self.assertEqual(response, {})
        self.assertIsNone(self.process.poll())


if __name__ == "__main__":
    unittest.main()
