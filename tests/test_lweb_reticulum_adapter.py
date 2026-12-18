import io
import unittest

from lweb_resource_engine import LWebResourceEngine
from lweb_reticulum_adapter import LWebReticulumAdapter, ReticulumAdapterError


class FakeIdentity:
    def __init__(self, identity_hash):
        self.hash = identity_hash


class FakeDestination:
    IN = 1
    OUT = 2
    SINGLE = 3

    def __init__(self, identity, direction, kind, app, aspect):
        self.identity = identity
        self.direction = direction
        self.callback = None
        self.announced = False

    def set_link_established_callback(self, callback):
        self.callback = callback

    def announce(self, app_data=None):
        self.announced = True


class FakeLink:
    ACCEPT_APP = 1

    def __init__(self, peer_identity, initiator=True):
        self.peer_identity = peer_identity
        self.initiator = initiator
        self.destination = type("Dest", (), {"identity": peer_identity})()
        self.link_id = b"l" * 16
        self.identifications = []

    def set_resource_strategy(self, value):
        self.strategy = value

    def set_resource_callback(self, callback):
        self.accept_callback = callback

    def set_resource_concluded_callback(self, callback):
        self.concluded_callback = callback

    def get_remote_identity(self):
        return self.peer_identity if not self.initiator else None

    def identify(self, identity):
        self.identifications.append(identity)


class FakeResource:
    COMPLETE = 6

    def __init__(self, data, link, metadata=None, auto_compress=True,
                 callback=None, progress_callback=None):
        self.data = data
        self.link = link
        self.metadata = metadata
        self.auto_compress = auto_compress
        self.callback = callback
        self.progress_callback = progress_callback
        self.status = self.COMPLETE


class FakeRNS:
    Destination = FakeDestination
    Link = FakeLink
    Resource = FakeResource


class Advertisement:
    def __init__(self, link, size):
        self.link = link
        self.size = size

    def get_data_size(self):
        return self.size


class ReticulumAdapterTests(unittest.TestCase):
    def setUp(self):
        self.local_identity = FakeIdentity(b"L" * 16)
        self.peer_identity = FakeIdentity(b"P" * 16)
        self.resources = LWebResourceEngine(max_resource_bytes=4096)
        self.resources.register_namespace("venice", allow_unsigned=True)
        self.adapter = LWebReticulumAdapter(
            self.resources,
            namespace_authority="venice",
            publisher_id="venice-peer-a",
            identity=self.local_identity,
            trusted_peers={self.peer_identity.hash: "venice-peer-b"},
            rns=FakeRNS,
            clock=lambda: 1000,
        )

    def test_start_registers_destination_and_announces(self):
        destination = self.adapter.start()
        self.assertTrue(destination.announced)
        self.assertIsNotNone(destination.callback)

    def test_initiator_identifies_and_link_is_bound(self):
        link = FakeLink(self.peer_identity, initiator=True)
        self.adapter._on_link_established(link)
        self.assertEqual(link.identifications, [self.local_identity])
        self.assertEqual(link.strategy, FakeLink.ACCEPT_APP)


    def test_host_callback_receives_established_link_for_resource_exchange(self):
        links = []
        adapter = LWebReticulumAdapter(
            self.resources,
            namespace_authority="venice",
            publisher_id="venice-peer-a",
            identity=self.local_identity,
            trusted_peers={self.peer_identity.hash: "venice-peer-b"},
            rns=FakeRNS,
            on_link=links.append,
        )
        link = FakeLink(self.peer_identity, initiator=True)
        adapter._on_link_established(link)
        self.assertEqual(links, [link])

    def test_admission_rejects_unknown_peer_and_oversize(self):
        unknown = FakeLink(FakeIdentity(b"X" * 16), initiator=True)
        self.adapter._bind_link(unknown)
        self.assertFalse(self.adapter._accept_resource(Advertisement(unknown, 10)))
        trusted = FakeLink(self.peer_identity, initiator=True)
        self.assertFalse(self.adapter._accept_resource(Advertisement(trusted, 4097)))
        self.assertTrue(self.adapter._accept_resource(Advertisement(trusted, 4096)))

    def test_receive_publishes_only_hash_verified_resource(self):
        body = b"fax-image-bytes"
        name = "lweb://venice/fax/point-reyes.pgm"
        metadata = {
            "v": 1,
            "n": name,
            "r": self.resources.rid_for(name),
            "q": 1,
            "c": self.resources.cid_for(body),
            "z": len(body),
            "m": "application/octet-stream",
            "si": None,
            "sv": None,
            "i": 1000,
            "e": None,
            "p": "venice-peer-b",
            "d": [],
            "s": None,
        }
        link = FakeLink(self.peer_identity, initiator=True)
        resource = FakeResource(io.BytesIO(body), link, metadata)
        receipt = self.adapter._receive_complete(resource)
        self.assertIsNotNone(receipt)
        self.assertEqual(receipt.manifest.canonical_name, name)
        self.assertEqual(self.resources.objects[metadata["c"]], body)

    def test_wrong_publisher_and_tampered_content_are_rejected(self):
        body = b"trusted body"
        name = "lweb://venice/a.bin"
        metadata = {
            "v": 1, "n": name,
            "r": self.resources.rid_for(name),
            "q": 1, "c": self.resources.cid_for(body), "z": len(body),
            "m": "application/octet-stream", "si": None, "sv": None,
            "i": 1000, "e": None, "p": "forged-publisher", "d": [], "s": None,
        }
        link = FakeLink(self.peer_identity, initiator=True)
        self.assertIsNone(self.adapter._receive_complete(FakeResource(io.BytesIO(body), link, metadata)))
        metadata["p"] = "venice-peer-b"
        self.assertIsNone(self.adapter._receive_complete(FakeResource(io.BytesIO(b"tampered"), link, metadata)))
        self.assertEqual(self.resources.objects, {})

    def test_duplicate_transfer_is_idempotent(self):
        body = b"same object"
        name = "lweb://venice/object.bin"
        self.resources.publish_local(
            name=name, body=body, revision=1, issued_at=1000,
            publisher="venice-peer-b",
        )
        metadata = {
            "v": 1, "n": name, "r": self.resources.rid_for(name), "q": 1,
            "c": self.resources.cid_for(body), "z": len(body),
            "m": "application/octet-stream", "si": None, "sv": None,
            "i": 1000, "e": None, "p": "venice-peer-b", "d": [], "s": None,
        }
        link = FakeLink(self.peer_identity, initiator=True)
        receipt = self.adapter._receive_complete(FakeResource(io.BytesIO(body), link, metadata))
        self.assertTrue(receipt.duplicate)
        self.assertEqual(len(self.resources.manifests[self.resources.rid_for(name)]), 1)

    def test_send_resource_uses_reticulum_resource_api_and_binary_metadata(self):
        body = b"local resource"
        name = "lweb://venice/outbound.bin"
        self.resources.publish_local(
            name=name, body=body, revision=1, issued_at=1000,
            publisher="venice-peer-a",
        )
        link = FakeLink(self.peer_identity, initiator=True)
        sent = self.adapter.send_resource(link, name)
        self.assertIsInstance(sent, FakeResource)
        self.assertEqual(sent.data, body)
        self.assertEqual(sent.metadata["n"], name)
        self.assertNotIn("canonical_name", sent.metadata)

    def test_send_rejects_untrusted_peer(self):
        link = FakeLink(FakeIdentity(b"X" * 16), initiator=True)
        with self.assertRaises(ReticulumAdapterError):
            self.adapter.send_resource(link, "lweb://venice/missing")


if __name__ == "__main__":
    unittest.main()
