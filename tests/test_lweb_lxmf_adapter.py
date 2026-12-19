import json
import unittest

import rp13_codec as codec
import rp13_rpj
from lweb_lxmf_adapter import LWebLXMFAdapter, LXMFAdapterError, PREFIX, TITLE


class Outcome:
    class Reason:
        value = "APPLIED"
    reason = Reason()


class FakeEngine:
    def __init__(self):
        self.applied = []
    def apply_frame(self, frame, now_ms, node_id):
        self.applied.append((frame, node_id))
        return Outcome()


class FakeDestination:
    def __init__(self, hash_value):
        self.hash = hash_value


class FakeMessage:
    def __init__(self, source_hash, destination_hash, content, title=TITLE, signature_validated=True):
        self.source_hash = source_hash
        self.destination_hash = destination_hash
        self.content = content
        self.title = title
        self.signature_validated = signature_validated
    def title_as_string(self):
        return self.title
    def content_as_string(self):
        return self.content


class FakeLXMessage:
    DIRECT = 1
    OPPORTUNISTIC = 2
    def __init__(self, destination, source, content, title, **kwargs):
        self.destination = destination
        self.source = source
        self.content = content
        self.title = title
        self.kwargs = kwargs


class FakeLXMF:
    LXMessage = FakeLXMessage


class FakeRouter:
    def register_delivery_callback(self, callback):
        self.callback = callback
    def handle_outbound(self, message):
        self.outbound = message


class LXMFAdapterTests(unittest.TestCase):
    def setUp(self):
        self.key = b"k" * 32
        self.local_key = b"l" * 32
        self.frame = codec.pack_hello(7, 0, 0, 1)
        self.peer_hash = b"P" * 16
        self.source = FakeDestination(b"L" * 16)
        self.peer = FakeDestination(self.peer_hash)
        self.router = FakeRouter()
        self.engine = FakeEngine()
        self.adapter = LWebLXMFAdapter(
            self.router, self.source, self.engine,
            local_node_id=8,
            trusted_sources={self.peer_hash: 7}, keyring={7: self.key, 8: self.local_key},
            lxmf=FakeLXMF, clock=lambda: 1000,
        )

    def test_send_frames_wraps_signed_rpj_in_lxmf_message(self):
        message = self.adapter.send_frames(
            self.peer, node_id=8, frames=[codec.pack_hello(8, 0, 0, 1)], key=self.local_key,
            desired_method=FakeLXMessage.DIRECT,
        )
        self.assertIs(message, self.router.outbound)
        self.assertEqual(message.title, TITLE)
        self.assertTrue(message.content.startswith(PREFIX))
        envelope = json.loads(message.content[len(PREFIX):])
        checked = rp13_rpj.validate_envelope(envelope, now_s=1000, keyring=self.adapter.keyring)
        self.assertEqual(checked.node_id, 8)
        self.assertEqual(checked.frames, (codec.pack_hello(8, 0, 0, 1),))

    def test_outbound_rejects_untrusted_destination(self):
        unknown = FakeDestination(b"X" * 16)
        with self.assertRaises(LXMFAdapterError):
            self.adapter.send_frames(
                unknown, node_id=8, frames=[codec.pack_hello(8, 0, 0, 1)],
                key=self.local_key,
            )

    def test_receive_requires_validated_lxmf_signature_and_trusted_binding(self):
        envelope = rp13_rpj.sign_envelope(timestamp=1000, node_id=7, frames=[self.frame], key=self.key)
        message = FakeMessage(self.peer_hash, self.source.hash, PREFIX + json.dumps(envelope))
        receipt = self.router.callback(message)
        self.assertIsNotNone(receipt)
        self.assertEqual(receipt.node_id, 7)
        self.assertEqual(len(self.engine.applied), 1)
        self.assertEqual(receipt.results[0]["r"], "APPLIED")

        forged = FakeMessage(self.peer_hash, self.source.hash, PREFIX + json.dumps(envelope), signature_validated=False)
        self.assertIsNone(self.router.callback(forged))

    def test_duplicate_is_not_applied_twice(self):
        envelope = rp13_rpj.sign_envelope(timestamp=1000, node_id=7, frames=[self.frame], key=self.key)
        message = FakeMessage(self.peer_hash, self.source.hash, PREFIX + json.dumps(envelope))
        first = self.router.callback(message)
        second = self.router.callback(message)
        self.assertFalse(first.duplicate)
        self.assertTrue(second.duplicate)
        self.assertEqual(len(self.engine.applied), 1)

    def test_source_node_mismatch_is_rejected(self):
        other = rp13_rpj.sign_envelope(timestamp=1000, node_id=8, frames=[codec.pack_hello(8, 0, 0, 1)], key=self.local_key)
        message = FakeMessage(self.peer_hash, self.source.hash, PREFIX + json.dumps(other))
        self.assertIsNone(self.router.callback(message))
        self.assertTrue(any("binding mismatch" in error for error in self.adapter.errors))


if __name__ == "__main__":
    unittest.main()
