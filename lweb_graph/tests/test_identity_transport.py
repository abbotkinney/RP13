import asyncio
import hashlib
import json
import ssl
import subprocess
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

import websockets
from nacl.signing import SigningKey

from lweb_graph.identity import ChallengeStore, IssuerAuthority, PublisherProofVerifier
from lweb_graph.identity_profile_v1 import (
    PROFILE_ID, Ed25519LWebIdentityProfileV1, create_proof, issue_credential, sign_graph_event,
)
from lweb_graph.identity_transport import (
    build_mtls_server_context, make_identity_ws_handler,
)
from lweb_graph.runtime import LWebGraphRuntime


class MapRuntime:
    def snapshot(self):
        return {"nodes": [], "links": []}


class AuthenticatedPublisherTransportTests(unittest.IsolatedAsyncioTestCase):
    """End-to-end TLS and Ed25519 tests; no mocked transport or signature checks."""

    @classmethod
    def setUpClass(cls):
        cls.temp = tempfile.TemporaryDirectory()
        cls.root = Path(cls.temp.name)

        def run(*args):
            subprocess.run(["openssl", *args], check=True, capture_output=True)

        run("req", "-x509", "-newkey", "rsa:2048", "-nodes",
            "-keyout", str(cls.root / "ca.key"), "-out", str(cls.root / "ca.crt"),
            "-subj", "/CN=RP13-Test-CA", "-days", "2")
        cls._make_leaf(run, "server", "serverAuth", "DNS:localhost,IP:127.0.0.1")
        cls._make_leaf(run, "alice", "clientAuth", None)
        cls._make_leaf(run, "unlisted", "clientAuth", None)
        cls.server_tls = build_mtls_server_context(
            certificate=str(cls.root / "server.crt"),
            private_key=str(cls.root / "server.key"),
            client_ca=str(cls.root / "ca.crt"),
        )
        cls.alice_tls = cls._client_context("alice")
        cls.unlisted_tls = cls._client_context("unlisted")
        # Fingerprint is over DER, not PEM. Convert with OpenSSL.
        der = subprocess.run(
            ["openssl", "x509", "-in", str(cls.root / "alice.crt"),
             "-outform", "DER"], check=True, capture_output=True
        ).stdout
        cls.alice_fingerprint = hashlib.sha256(der).hexdigest()

    @classmethod
    def _make_leaf(cls, run, name, usage, san):
        run("req", "-newkey", "rsa:2048", "-nodes",
            "-keyout", str(cls.root / f"{name}.key"),
            "-out", str(cls.root / f"{name}.csr"),
            "-subj", f"/CN={name}")
        ext = cls.root / f"{name}.ext"
        lines = [f"extendedKeyUsage={usage}"]
        if san:
            lines.append(f"subjectAltName={san}")
        ext.write_text("\n".join(lines) + "\n", encoding="utf-8")
        run("x509", "-req", "-in", str(cls.root / f"{name}.csr"),
            "-CA", str(cls.root / "ca.crt"), "-CAkey", str(cls.root / "ca.key"),
            "-CAcreateserial", "-out", str(cls.root / f"{name}.crt"),
            "-days", "2", "-extfile", str(ext))
        (cls.root / f"{name}.key").chmod(0o600)

    @classmethod
    def _client_context(cls, name):
        context = ssl.create_default_context(
            ssl.Purpose.SERVER_AUTH, cafile=str(cls.root / "ca.crt")
        )
        context.load_cert_chain(str(cls.root / f"{name}.crt"),
                                str(cls.root / f"{name}.key"))
        return context

    @classmethod
    def tearDownClass(cls):
        cls.temp.cleanup()

    def make_stack(self, *, revoked=False, ttl=120):
        self.issuer_seed = bytes([31]) * 32
        self.participant_seed = bytes([47]) * 32
        issuer = SigningKey(self.issuer_seed)
        participant = SigningKey(self.participant_seed)
        now = datetime.now(timezone.utc).replace(microsecond=0)
        self.credential = issue_credential(
            issuer_seed=self.issuer_seed, issuer_pid="owner:root",
            namespace="participants", participant_pid="participant:alice",
            credential_id="alice-device-1",
            subject_public_key=bytes(participant.verify_key),
            not_before=(now - timedelta(minutes=1)).isoformat().replace("+00:00", "Z"),
            expires_at=(now + timedelta(days=30)).isoformat().replace("+00:00", "Z"),
        )
        self.credential["status"] = "ACTIVE"
        self.challenges = ChallengeStore(ttl_seconds=ttl)
        self.verifier = PublisherProofVerifier(
            authorities={"owner:root": IssuerAuthority(
                issuer_pid="owner:root", namespace="participants",
                public_key=bytes(issuer.verify_key),
                proof_profiles=frozenset({PROFILE_ID}),
            )},
            profile_verifiers={PROFILE_ID: Ed25519LWebIdentityProfileV1()},
            credential_resolver=lambda ref: (
                self.credential if ref == self.credential["credentialRef"] else None
            ),
            proof_resolver=lambda _ref: None,
            revocation_checker=lambda _ref: True if revoked else False,
            challenges=self.challenges, audience="rp13-graph:test-host",
        )
        self.runtime = LWebGraphRuntime(MapRuntime(), validate_event=self.verifier)
        handler = make_identity_ws_handler(
            self.runtime, self.verifier,
            {self.alice_fingerprint: "participant:alice"},
        )
        return handler

    def with_server(self, handler):
        return websockets.serve(handler, "127.0.0.1", 0, ssl=self.server_tls,
                                max_size=1_500_000)

    def open_connection(self, server, context=None):
        port = server.sockets[0].getsockname()[1]
        return websockets.connect(
            f"wss://127.0.0.1:{port}", ssl=context or self.alice_tls,
            max_size=1_500_000,
        )

    async def issue_challenge(self, ws):
        await ws.send('{"type":"challenge_request"}')
        result = json.loads(await ws.recv())
        self.assertEqual(result["type"], "challenge")
        return result["challenge"]

    def make_publish(self, challenge, *, signature_ok=True, event_signature_ok=True, pid=None):
        proof = create_proof(
            participant_seed=self.participant_seed,
            credential=self.credential, challenge=challenge,
        )
        if not signature_ok:
            proof["participantSignature"] = "A" * 86
        if pid is not None:
            proof["participantPid"] = pid
        now = datetime.now(timezone.utc).replace(microsecond=0)
        event = {
            "topic": {"namespace": "test", "name": "events"},
            "kind": "note", "payload": "aGk", "contentType": "text/plain",
            "createdAt": now.isoformat().replace("+00:00", "Z"),
            "publisherPid": pid or "participant:alice",
        }
        event["eventSignature"] = sign_graph_event(\n            participant_seed=self.participant_seed, event=event, proof=proof,\n        )\n        if not event_signature_ok:\n            event["eventSignature"] = "A" * 86\n        return {"type": "publish", "event": event, "proof": proof}

    async def test_real_mtls_ed25519_challenge_proof_and_publish(self):
        handler = self.make_stack()
        async with self.with_server(handler) as server:
            async with self.open_connection(server) as ws:
                ready = json.loads(await ws.recv())
                self.assertEqual(ready["participantPid"], "participant:alice")
                challenge = await self.issue_challenge(ws)
                await ws.send(json.dumps(self.make_publish(challenge)))
                result = json.loads(await ws.recv())
                self.assertEqual(result["type"], "publish_result")
                self.assertEqual(result["receipt"]["status"], "ACCEPTED_LOCAL")
                query = await self.runtime.query({"namespace": "test", "name": "events"})
                self.assertEqual(len(query["events"]), 1)
                self.assertEqual(query["events"][0].publisher_pid, "participant:alice")
        await self.runtime.close()

    async def test_unknown_client_certificate_is_rejected(self):
        handler = self.make_stack()
        async with self.with_server(handler) as server:
            with self.assertRaises(websockets.exceptions.ConnectionClosed):
                async with self.open_connection(server, self.unlisted_tls) as ws:
                    await ws.recv()
        await self.runtime.close()

    async def test_bad_signature_is_rejected_without_consuming_challenge(self):
        handler = self.make_stack()
        async with self.with_server(handler) as server:
            async with self.open_connection(server) as ws:
                await ws.recv()
                challenge = await self.issue_challenge(ws)
                await ws.send(json.dumps(
                    self.make_publish(challenge, signature_ok=False)))
                self.assertEqual(json.loads(await ws.recv())["type"], "rejected")
                await ws.send(json.dumps(self.make_publish(challenge)))
                self.assertEqual(json.loads(await ws.recv())["type"], "publish_result")
        await self.runtime.close()

    async def test_event_signature_binds_published_payload(self):
        handler = self.make_stack()
        async with self.with_server(handler) as server:
            async with self.open_connection(server) as ws:
                await ws.recv()
                challenge = await self.issue_challenge(ws)
                await ws.send(json.dumps(
                    self.make_publish(challenge, event_signature_ok=False)))
                self.assertEqual(json.loads(await ws.recv())["type"], "rejected")
                query = await self.runtime.query({"namespace": "test", "name": "events"})
                self.assertEqual(query["events"], [])
        await self.runtime.close()

    async def test_pid_substitution_and_replay_are_rejected(self):
        handler = self.make_stack()
        async with self.with_server(handler) as server:
            async with self.open_connection(server) as ws:
                await ws.recv()
                challenge = await self.issue_challenge(ws)
                await ws.send(json.dumps(
                    self.make_publish(challenge, pid="participant:mallory")))
                self.assertEqual(json.loads(await ws.recv())["type"], "rejected")
                request = self.make_publish(challenge)
                await ws.send(json.dumps(request))
                self.assertEqual(json.loads(await ws.recv())["type"], "publish_result")
                await ws.send(json.dumps(request))
                self.assertEqual(json.loads(await ws.recv())["type"], "rejected")
        await self.runtime.close()

    async def test_revoked_credential_fails_closed(self):
        handler = self.make_stack(revoked=True)
        async with self.with_server(handler) as server:
            async with self.open_connection(server) as ws:
                await ws.recv()
                challenge = await self.issue_challenge(ws)
                await ws.send(json.dumps(self.make_publish(challenge)))
                self.assertEqual(json.loads(await ws.recv())["type"], "rejected")
        await self.runtime.close()

    async def test_expired_challenge_is_rejected(self):
        handler = self.make_stack(ttl=1)
        async with self.with_server(handler) as server:
            async with self.open_connection(server) as ws:
                await ws.recv()
                challenge = await self.issue_challenge(ws)
                await asyncio.sleep(1.1)
                await ws.send(json.dumps(self.make_publish(challenge)))
                self.assertEqual(json.loads(await ws.recv())["type"], "rejected")
        await self.runtime.close()

    async def test_challenge_cannot_cross_disconnected_sessions(self):
        handler = self.make_stack()
        async with self.with_server(handler) as server:
            async with self.open_connection(server) as first:
                await first.recv()
                challenge = await self.issue_challenge(first)
            async with self.open_connection(server) as second:
                await second.recv()
                await second.send(json.dumps(self.make_publish(challenge)))
                self.assertEqual(json.loads(await second.recv())["type"], "rejected")
        await self.runtime.close()


if __name__ == "__main__":
    unittest.main()
