import base64
import hashlib
import http.client
import json
import tempfile
import threading
import time
import unittest
from http.server import HTTPServer
from pathlib import Path
from types import SimpleNamespace

import rp13_codec as codec
import rp13_rpj
from lsi1 import decode_bytes_field
from nozzle_v2 import NozzleV2
from phonecian_resource_signing import PhonecianResourceSigner
from rp13_rpj_server import Gateway, make_handler


ROOT = Path(__file__).resolve().parents[1]


class LWebServerVerticalSliceTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.keys = {100: b"h" * 32, 10: b"p" * 32, 11: b"q" * 32}
        self.gateway = Gateway(
            codec.pack_anchor(340000000, -1184000000),
            self.keys,
            resource_root=Path(self.temp.name) / "resources",
            resource_signing_seed=b"r" * 32,
            game_profile_path=ROOT / "game_profile_v1.json",
            service_callers={0xFF01: {10}},
            nozzle=NozzleV2(),
        )
        self.server = HTTPServer(("127.0.0.1", 0), make_handler(self.gateway))
        self.server.gateway = self.gateway
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.conn = http.client.HTTPConnection("127.0.0.1", self.server.server_port, timeout=5)

    def tearDown(self):
        self.conn.close()
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=2)
        self.gateway.close()
        self.temp.cleanup()

    def post_frame(self, frame, node_id):
        now = int(time.time())
        envelope = rp13_rpj.sign_envelope(
            timestamp=now, node_id=node_id, frames=[frame],
            key=self.keys[node_id], expires_at=now + 120,
        )
        self.conn.request(
            "POST", "/v1/frames", body=json.dumps(envelope),
            headers={"Content-Type": "application/json"},
        )
        response = self.conn.getresponse()
        raw = response.read()
        return response.status, json.loads(raw) if raw else {}

    def test_authenticated_13_byte_anycast_returns_signed_games_resource_through_nozzle(self):
        open_frame = codec.pack_web_open(1, 250, 100, 0, 0, "gateway")
        self.assertEqual(len(open_frame), 13)
        status, opened = self.post_frame(open_frame, 100)
        self.assertEqual(status, 202)
        self.assertEqual(opened["results"][0]["r"], "APPLIED")

        action_frame = codec.pack_web_action(
            1, 1, 10, arg=b"\xff\x01games\x00",
        )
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
        self.assertEqual(resource_json["signature_profile"],
                         "PHONECIAN-OSCAR-RESOURCE-MANIFEST-V1")

        nozzle = self.gateway.nozzle.snapshot()["identities"]
        self.assertEqual(nozzle["10"]["ingress_frames"], 1)
        self.assertEqual(nozzle["10"]["egress_frames"], 1)
        self.assertEqual(nozzle["100"]["ingress_frames"], 1)
        self.assertEqual(nozzle["100"]["egress_frames"], 1)
        self.assertEqual(self.gateway.nozzle.snapshot()["enabled"], True)

    def test_service_dispatch_denies_unlisted_authenticated_caller(self):
        open_frame = codec.pack_web_open(1, 250, 100, 0, 0, "gateway")
        self.assertEqual(self.post_frame(open_frame, 100)[0], 202)
        action_frame = codec.pack_web_action(1, 1, 11, arg=b"\xff\x01games\x00")
        status, response = self.post_frame(action_frame, 11)
        self.assertEqual(status, 202)
        self.assertEqual(response["results"][0]["service_result"]["status"], "PERMISSION_DENIED")

    def test_nozzle_master_off_switch_blocks_ingress(self):
        self.gateway.nozzle.set_enabled(False)
        frame = codec.pack_hello(100, codec.CAP_WEB, 0, 1)
        status, response = self.post_frame(frame, 100)
        self.assertEqual(status, 429)
        self.assertEqual(response, {})


if __name__ == "__main__":
    unittest.main()
