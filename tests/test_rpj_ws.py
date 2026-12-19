import asyncio
import json
import tempfile
import time
import unittest

import rp13_codec as codec
import rp13_rpj
from rp13_rpj_ws import StreamGateway, relay_signal
from rp13_rpj_sessions import RPJSessionIssuer, SessionError


class FakeSocket:
    def __init__(self):
        self.sent = []
    async def send(self, message):
        self.sent.append(message)


class RPJWebSocketGatewayTests(unittest.TestCase):
    def setUp(self):
        self.key = b"w" * 32
        self.anchors = codec.pack_anchor(340000000, -1184000000)
        self.temp = tempfile.TemporaryDirectory()
        self.sessions = RPJSessionIssuer(b"s" * 32, {"one-use-browser-join-code": {"node_id": 7, "gateway_id": 7007},
             "second-browser-join-code": {"node_id": 8, "gateway_id": 8008}},
                                         store_path=self.temp.name + "/sessions.sqlite3")
        self.token, self.claims = self.sessions.issue("one-use-browser-join-code", gateway_id=7007)
        self.peer_token, self.peer_claims = self.sessions.issue("second-browser-join-code", gateway_id=8008)
        self.gateway = StreamGateway(self.anchors, {7: self.key}, "read-secret", self.sessions)
        self.frame = codec.pack_hello(
            7, codec.CAP_WEB, codec.anchors_crc32(self.anchors), 1,
        )
        self.payload = rp13_rpj.sign_envelope(
            timestamp=int(time.time()), node_id=7,
            frames=[self.frame], key=self.key, correlation_id="ws-test",
        )

    def tearDown(self):
        self.sessions.db.close()
        self.temp.cleanup()

    def test_subscriber_token_required(self):
        self.assertTrue(self.gateway.authorize_subscriber("read-secret"))
        self.assertEqual(self.gateway.authorize_subscriber(self.token).gateway_id, 7007)
        self.assertFalse(self.gateway.authorize_subscriber("wrong"))
        self.assertFalse(self.gateway.authorize_subscriber(None))

    def test_signed_frame_is_applied_and_emitted(self):
        event = self.gateway.process(self.payload, self.claims)
        self.assertEqual(event["type"], "rpj.frames")
        self.assertEqual(event["status"], "accepted")
        self.assertEqual(event["c"], "ws-test")
        self.assertEqual(event["frames"], [self.frame.hex()])

    def test_rendezvous_relay_binds_sender_and_targets_authenticated_peer(self):
        sender, peer = FakeSocket(), FakeSocket()
        self.gateway.clients[sender] = self.claims
        self.gateway.clients[peer] = self.peer_claims
        payload = {
            "op": "offer", "to": 8008, "from": 9999,
            "description": {"type": "offer", "sdp": "example"},
            "announcement": {"gateway_id": 7007}, "signature": "signed-by-browser"
        }
        asyncio.run(relay_signal(sender, payload, self.gateway))
        self.assertEqual(len(peer.sent), 1)
        event = json.loads(peer.sent[0])
        self.assertEqual(event["type"], "rpj.signal")
        self.assertEqual(event["from"], 7007)
        self.assertEqual(event["to"], 8008)
        self.assertEqual(event["signature"], "signed-by-browser")
        self.assertEqual(sender.sent, [])

    def test_read_only_legacy_session_cannot_use_rendezvous(self):
        sender = FakeSocket()
        self.gateway.clients[sender] = {"gateway_id": None, "node_id": None}
        asyncio.run(relay_signal(sender, {"op":"announce","announcement":{"gateway_id":7}}, self.gateway))
        self.assertEqual(json.loads(sender.sent[0])["error"], "identity_session_required_for_rendezvous")

    def test_session_cannot_publish_for_another_node(self):
        other = rp13_rpj.sign_envelope(timestamp=int(time.time()), node_id=8,
            frames=[codec.pack_hello(8, codec.CAP_WEB, codec.anchors_crc32(self.anchors), 1)], key=b"x" * 32)
        with self.assertRaises(rp13_rpj.RPJError):
            self.gateway.process(other, self.claims)

    def test_duplicate_envelope_is_not_reapplied(self):
        first = self.gateway.process(self.payload, self.claims)
        second = self.gateway.process(self.payload, self.claims)
        self.assertEqual(first["status"], "accepted")
        self.assertEqual(second["type"], "rpj.duplicate")


if __name__ == "__main__":
    unittest.main()
