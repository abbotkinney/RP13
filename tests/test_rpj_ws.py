import tempfile
import time
import unittest

import rp13_codec as codec
import rp13_rpj
from rp13_rpj_ws import StreamGateway
from rp13_rpj_sessions import RPJSessionIssuer, SessionError


class RPJWebSocketGatewayTests(unittest.TestCase):
    def setUp(self):
        self.key = b"w" * 32
        self.anchors = codec.pack_anchor(340000000, -1184000000)
        self.temp = tempfile.TemporaryDirectory()
        self.sessions = RPJSessionIssuer(b"s" * 32, {"one-use-browser-join-code": {"node_id": 7, "gateway_id": 7007}},
                                         store_path=self.temp.name + "/sessions.sqlite3")
        self.token, self.claims = self.sessions.issue("one-use-browser-join-code", gateway_id=7007)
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
