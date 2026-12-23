import base64
import http.client
import json
import tempfile
import threading
import unittest
from pathlib import Path
from http.server import HTTPServer

import rp13_codec as codec
import rp13_rpj
from rp13_rpj_server import Gateway, make_handler
from rp13_rpj_sessions import RPJSessionIssuer


class RPJHostSessionBridgeTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.db = str(Path(self.temp.name) / "sessions.sqlite3")
        self.key = b"h" * 32
        self.anchors = codec.pack_anchor(340000000, -1184000000)
        self.issuer = RPJSessionIssuer(
            b"s" * 32,
            {"join-code-one-use-123456": {"node_id": 7, "gateway_id": 4097}},
            store_path=self.db,
        )
        self.gateway = Gateway(self.anchors, {7: self.key}, session_issuer=self.issuer, allowed_origins=["https://canoe.example"])
        self.server = HTTPServer(("127.0.0.1", 0), make_handler(self.gateway))
        self.server.gateway = self.gateway
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.conn = http.client.HTTPConnection("127.0.0.1", self.server.server_port, timeout=3)
        self.frame = codec.pack_hello(7, codec.CAP_WEB, codec.anchors_crc32(self.anchors), 1)

    def tearDown(self):
        self.conn.close()
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=2)
        self.gateway.close()
        self.issuer.db.close()
        self.temp.cleanup()

    def post(self, path, body, token=None):
        headers = {"Content-Type": "application/json"}
        if token:
            headers["Authorization"] = "Bearer " + token
        self.conn.request("POST", path, body=json.dumps(body), headers=headers)
        response = self.conn.getresponse()
        data = json.loads(response.read())
        return response.status, data

    def test_browser_cors_preflight_is_exact_origin_allowlisted(self):
        self.conn.request("OPTIONS", "/v1/session", headers={
            "Origin": "https://canoe.example",
            "Access-Control-Request-Method": "POST",
            "Access-Control-Request-Headers": "content-type,authorization",
        })
        response = self.conn.getresponse()
        response.read()
        self.assertEqual(response.status, 204)
        self.assertEqual(response.getheader("Access-Control-Allow-Origin"), "https://canoe.example")
        self.conn.request("OPTIONS", "/v1/session", headers={"Origin": "https://evil.example"})
        denied = self.conn.getresponse()
        denied.read()
        self.assertEqual(denied.status, 403)

    def test_disallowed_post_origin_cannot_redeem_invite(self):
        self.conn.request("POST", "/v1/session", body=json.dumps({
            "join_code": "join-code-one-use-123456", "gateway_id": 4097
        }), headers={"Content-Type":"application/json","Origin":"https://evil.example"})
        response = self.conn.getresponse()
        response.read()
        self.assertEqual(response.status, 403)

    def test_join_code_issues_scoped_session_and_host_signer_signs_frame(self):
        status, session = self.post("/v1/session", {"join_code": "join-code-one-use-123456", "gateway_id": 4097})
        self.assertEqual(status, 201)
        self.assertIn("publish", session["scopes"])
        self.assertEqual(session["node_id"], 7)
        status, envelope = self.post("/v1/sign", {"frame": base64.b64encode(self.frame).decode()}, session["token"])
        self.assertEqual(status, 200)
        checked = rp13_rpj.validate_envelope(envelope, keyring={7: self.key})
        self.assertEqual(checked.node_id, 7)
        self.assertEqual(checked.frames, (self.frame,))

    def test_join_code_is_consumed_and_node_origin_is_bound(self):
        status, session = self.post("/v1/session", {"join_code": "join-code-one-use-123456", "gateway_id": 4097})
        self.assertEqual(status, 201)
        status, _ = self.post("/v1/session", {"join_code": "join-code-one-use-123456", "gateway_id": 4097})
        self.assertEqual(status, 401)
        other = codec.pack_hello(8, codec.CAP_WEB, codec.anchors_crc32(self.anchors), 1)
        status, _ = self.post("/v1/sign", {"frame": base64.b64encode(other).decode()}, session["token"])
        self.assertEqual(status, 403)


if __name__ == "__main__":
    unittest.main()
