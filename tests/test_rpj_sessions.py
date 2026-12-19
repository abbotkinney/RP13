import tempfile
import unittest
from pathlib import Path

from rp13_rpj_sessions import RPJSessionIssuer, SessionError


class RPJSessionTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = str(Path(self.tmp.name) / "sessions.sqlite3")
        self.clock = [1000]
        self.issuer = RPJSessionIssuer(
            b"s" * 32,
            {"invite-once-123456789": {"node_id": 7, "gateway_id": 7007}},
            now=lambda: self.clock[0],
            store_path=self.path,
        )

    def tearDown(self):
        self.issuer.db.close()
        self.tmp.cleanup()

    def test_issue_and_verify_scoped_session(self):
        token, claims = self.issuer.issue("invite-once-123456789", gateway_id=7007)
        verified = self.issuer.verify(token, scope="publish")
        self.assertEqual(verified.node_id, 7)
        self.assertEqual(verified.gateway_id, 7007)
        self.assertEqual(verified.expires_at, 1600)
        self.assertIn("signal", claims.scopes)

    def test_invitation_is_single_use_and_persistent(self):
        token, _ = self.issuer.issue("invite-once-123456789", gateway_id=7007)
        with self.assertRaises(SessionError):
            self.issuer.issue("invite-once-123456789", gateway_id=7007)
        self.issuer.db.close()
        second = RPJSessionIssuer(b"s" * 32, {"invite-once-123456789": {"node_id": 7, "gateway_id": 7007}},
                                  now=lambda: self.clock[0], store_path=self.path)
        try:
            with self.assertRaises(SessionError):
                second.issue("invite-once-123456789", gateway_id=7007)
            self.assertEqual(second.verify(token).node_id, 7)
        finally:
            second.db.close()

    def test_wrong_gateway_and_tampering_are_rejected(self):
        with self.assertRaises(SessionError):
            self.issuer.issue("invite-once-123456789", gateway_id=8)
        token, _ = self.issuer.issue("invite-once-123456789", gateway_id=7007)
        with self.assertRaises(SessionError):
            self.issuer.verify(token[:-1] + ("A" if token[-1] != "A" else "B"))

    def test_expired_session_is_rejected(self):
        token, _ = self.issuer.issue("invite-once-123456789", gateway_id=7007)
        self.clock[0] = 1600
        with self.assertRaises(SessionError):
            self.issuer.verify(token)

    def test_invalid_scope_is_rejected(self):
        token, _ = self.issuer.issue("invite-once-123456789", gateway_id=7007)
        with self.assertRaises(SessionError):
            self.issuer.verify(token, scope="admin")


if __name__ == "__main__":
    unittest.main()
