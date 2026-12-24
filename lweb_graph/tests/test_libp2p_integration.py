import asyncio
import secrets
import socket
import unittest
from datetime import datetime, timedelta, timezone

from nacl.signing import SigningKey

from lweb_graph.federation import FederatedGraphEventValidator
from lweb_graph.identity import ChallengeStore, IssuerAuthority, PublisherProofVerifier
from lweb_graph.identity_profile_v1 import (
    PROFILE_ID, Ed25519LWebIdentityProfileV1, issue_credential, create_proof,
    sign_graph_event,
)
from lweb_graph.libp2p_service import Libp2pGossipSubService
from lweb_graph.runtime import LWebGraphRuntime


class MapRuntime:
    def snapshot(self):
        return {"nodes": [], "links": []}


def free_port():
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


class RealLibp2pGraphFederationTests(unittest.IsolatedAsyncioTestCase):
    """Two real libp2p hosts exchange a participant-signed Graph event."""

    async def test_two_real_nodes_exchange_and_independently_verify_event(self):
        issuer_seed = bytes([61]) * 32
        participant_seed = bytes([73]) * 32
        issuer = SigningKey(issuer_seed)
        participant = SigningKey(participant_seed)
        now = datetime.now(timezone.utc).replace(microsecond=0)
        credential = issue_credential(
            issuer_seed=issuer_seed,
            issuer_pid="owner:root",
            namespace="participants",
            participant_pid="participant:alice",
            credential_id="alice-key-1",
            subject_public_key=bytes(participant.verify_key),
            not_before=(now - timedelta(minutes=1)).isoformat().replace("+00:00", "Z"),
            expires_at=(now + timedelta(days=10)).isoformat().replace("+00:00", "Z"),
        )
        credential["status"] = "ACTIVE"

        proof_registry = {}
        challenge_store = ChallengeStore()
        verifier_a = PublisherProofVerifier(
            authorities={"owner:root": IssuerAuthority(
                issuer_pid="owner:root", namespace="participants",
                public_key=bytes(issuer.verify_key),
                proof_profiles=frozenset({PROFILE_ID}),
            )},
            profile_verifiers={PROFILE_ID: Ed25519LWebIdentityProfileV1()},
            credential_resolver=lambda ref: credential if ref == credential["credentialRef"] else None,
            proof_resolver=lambda ref: proof_registry.get(ref),
            revocation_checker=lambda _ref: False,
            challenges=challenge_store,
            audience="rp13-graph:integration",
        )
        verifier_b = PublisherProofVerifier(
            authorities={"owner:root": IssuerAuthority(
                issuer_pid="owner:root", namespace="participants",
                public_key=bytes(issuer.verify_key),
                proof_profiles=frozenset({PROFILE_ID}),
            )},
            profile_verifiers={PROFILE_ID: Ed25519LWebIdentityProfileV1()},
            credential_resolver=lambda ref: credential if ref == credential["credentialRef"] else None,
            proof_resolver=lambda _ref: None,
            revocation_checker=lambda _ref: False,
            challenges=ChallengeStore(),
            audience="rp13-graph:integration",
        )

        trusted_a, trusted_b = set(), set()
        validator_a = FederatedGraphEventValidator(verifier_a, trusted_peer_ids=trusted_a)
        validator_b = FederatedGraphEventValidator(verifier_b, trusted_peer_ids=trusted_b)
        topic = {"namespace": "integration", "name": "signed-events"}
        runtime_a = LWebGraphRuntime(MapRuntime(), validate_event=verifier_a)
        runtime_b = LWebGraphRuntime(MapRuntime(), validate_event=verifier_b)
        received = asyncio.Event()

        async def receive_a(event, peer_id):
            await runtime_a.publish_remote(event, peer_id=peer_id, validator=validator_a)

        async def receive_b(event, peer_id):
            await runtime_b.publish_remote(event, peer_id=peer_id, validator=validator_b)
            received.set()

        service_a = Libp2pGossipSubService(
            seed=bytes([11]) * 32, listen_host="127.0.0.1",
            listen_port=free_port(), topics=[topic], validate_event=validator_a,
            on_event=receive_a,
        )
        service_b = None
        try:
            await service_a.start()
            service_b = Libp2pGossipSubService(
                seed=bytes([12]) * 32, listen_host="127.0.0.1",
                listen_port=free_port(), peer_addresses=[service_a.listen_addresses[0]],
                topics=[topic], validate_event=validator_b, on_event=receive_b,
            )
            trusted_b.add(service_a.peer_id)
            await service_b.start()
            trusted_a.add(service_b.peer_id)
            runtime_a.transport = service_a
            runtime_b.transport = service_b

            challenge = challenge_store.issue(
                participant_pid="participant:alice",
                audience="rp13-graph:integration",
                purpose="lweb.graph.publish",
            )
            proof = create_proof(
                participant_seed=participant_seed,
                credential=credential,
                challenge=challenge,
            )
            proof_ref = "integration-proof-" + secrets.token_hex(8)
            proof_registry[proof_ref] = proof
            event = {
                "topic": topic,
                "kind": "integration-test",
                "payload": b"real libp2p delivery",
                "contentType": "text/plain",
                "createdAt": now.isoformat().replace("+00:00", "Z"),
                "expiresAt": None,
                "publisherPid": "participant:alice",
                "proof": {
                    "participantPid": "participant:alice",
                    "credentialRef": credential["credentialRef"],
                    "proofRef": proof_ref,
                    "proofProfile": PROFILE_ID,
                },
                "publisherProof": proof,
            }
            event["eventSignature"] = sign_graph_event(
                participant_seed=participant_seed, event=event, proof=proof
            )
            receipt = await runtime_a.publish(event)
            self.assertEqual(receipt["status"], "ACCEPTED_LOCAL")
            await asyncio.wait_for(received.wait(), timeout=25)
            remote = await runtime_b.query(topic)
            self.assertEqual(len(remote["events"]), 1)
            self.assertEqual(remote["events"][0].payload, b"real libp2p delivery")
            self.assertEqual(remote["events"][0].publisher_pid, "participant:alice")
            self.assertEqual(remote["events"][0].proof["credentialRef"],
                             credential["credentialRef"])
        finally:
            await runtime_a.close()
            if service_b is not None:
                await runtime_b.close()
            else:
                await runtime_b.close()


if __name__ == "__main__":
    unittest.main()
