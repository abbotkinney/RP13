"""Conformance tests for the experimental unified RP13E protected profile."""
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from pathlib import Path

import rp13_codec as codec
from rp13_engine import PROFILE_RP13E, PROFILE_RP13_V1, UnifiedRP13Engine
from rp13_protected_profile import (
    MNP_WIRE_SIZE,
    MIN_WIRE_SIZE,
    RP13EAdapter,
    SQLiteReplayStore,
    SQLiteSendCounterStore,
    seal_frame,
    seal_next_frame,
)
from rp13_protected_types import ProtectedSession


KEY = bytes.fromhex("11" * 32)
EPOCH = 7


class ProtectedProfileTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db_path = str(Path(self.tmp.name) / "replay.sqlite3")
        self.sender = ProtectedSession(
            peer_id=2, local_id=1, key=KEY, key_epoch=EPOCH
        )
        self.receiver = ProtectedSession(
            peer_id=1, local_id=2, key=KEY, key_epoch=EPOCH
        )
        self.adapter = RP13EAdapter(SQLiteReplayStore(self.db_path))
        self.hello = codec.pack_hello(
            1, codec.CAP_WEB, codec.anchors_crc32(bytes(8)), 1
        )

    def tearDown(self):
        self.tmp.cleanup()

    def test_wire_size_and_round_trip(self):
        wire = seal_frame(self.hello, self.sender, 1)
        self.assertEqual(len(wire), MIN_WIRE_SIZE)
        admitted = self.adapter.verify_and_admit(wire, self.receiver)
        self.assertEqual(admitted.inner_frame, self.hello)
        self.assertEqual(admitted.peer_id, 1)
        self.assertIsNone(admitted.mnp)

    def test_mnp_is_inside_authenticated_ciphertext(self):
        wire = seal_frame(self.hello, self.sender, 1, mnp_bridge=0x21)
        self.assertEqual(len(wire), MNP_WIRE_SIZE)
        admitted = self.adapter.verify_and_admit(wire, self.receiver)
        self.assertEqual(admitted.inner_frame, self.hello)
        self.assertEqual(admitted.mnp["bridge"], 0x21)
        changed = bytearray(wire)
        changed[-17] ^= 0x01
        with self.assertRaises(Exception):
            RP13EAdapter(SQLiteReplayStore(str(Path(self.tmp.name) / "other.sqlite3"))).verify_and_admit(
                bytes(changed), self.receiver
            )

    def test_reserved_mnp_verbs_are_rejected(self):
        with self.assertRaises(ValueError):
            seal_frame(self.hello, self.sender, 1, mnp_bridge=0x60)

    def test_tampered_ciphertext_or_tag_rejected(self):
        wire = bytearray(seal_frame(self.hello, self.sender, 1))
        wire[13] ^= 0x80
        with self.assertRaises(Exception):
            self.adapter.verify_and_admit(bytes(wire), self.receiver)

    def test_wrong_peer_binding_rejected(self):
        wrong_receiver = ProtectedSession(
            peer_id=3, local_id=2, key=KEY, key_epoch=EPOCH
        )
        wire = seal_frame(self.hello, self.sender, 1)
        with self.assertRaises(Exception):
            self.adapter.verify_and_admit(wire, wrong_receiver)

    def test_epoch_mismatch_rejected(self):
        wrong_epoch = ProtectedSession(
            peer_id=1, local_id=2, key=KEY, key_epoch=EPOCH + 1
        )
        wire = seal_frame(self.hello, self.sender, 1)
        with self.assertRaises(Exception):
            self.adapter.verify_and_admit(wire, wrong_epoch)

    def test_replay_rejected_after_store_reopen(self):
        wire = seal_frame(self.hello, self.sender, 1)
        self.adapter.verify_and_admit(wire, self.receiver)
        reopened = RP13EAdapter(SQLiteReplayStore(self.db_path))
        with self.assertRaises(Exception):
            reopened.verify_and_admit(wire, self.receiver)

    def test_sender_counter_is_durable_and_allocated_atomically(self):
        sender_store = SQLiteSendCounterStore(self.db_path)
        wire1 = seal_next_frame(self.hello, self.sender, sender_store)
        wire2 = seal_next_frame(self.hello, self.sender, sender_store)
        self.assertEqual(int.from_bytes(wire1[5:13], "big"), 1)
        self.assertEqual(int.from_bytes(wire2[5:13], "big"), 2)
        self.adapter.verify_and_admit(wire1, self.receiver)
        self.adapter.verify_and_admit(wire2, self.receiver)
        reopened = SQLiteSendCounterStore(self.db_path)
        wire3 = seal_next_frame(self.hello, self.sender, reopened)
        self.assertEqual(int.from_bytes(wire3[5:13], "big"), 3)

    def test_sender_counter_refuses_retired_epoch(self):
        sender_store = SQLiteSendCounterStore(self.db_path)
        self.assertEqual(sender_store.next_counter(1, 2, EPOCH + 1), 1)
        with self.assertRaises(ValueError):
            sender_store.next_counter(1, 2, EPOCH)

    def test_unsigned_64_bit_counter_persists_without_sqlite_overflow(self):
        from rp13_protected_profile import MAX_COUNTER
        wire = seal_frame(self.hello, self.sender, MAX_COUNTER)
        admitted = self.adapter.verify_and_admit(wire, self.receiver)
        self.assertEqual(admitted.counter, MAX_COUNTER)
        reopened = RP13EAdapter(SQLiteReplayStore(self.db_path))
        with self.assertRaises(Exception):
            reopened.verify_and_admit(wire, self.receiver)

    def test_concurrent_replay_admission_allows_only_one_winner(self):
        stores = [
            SQLiteReplayStore(self.db_path),
            SQLiteReplayStore(self.db_path),
        ]
        barrier = Barrier(2)

        def attempt(store):
            barrier.wait()
            return store.accept(2, 1, EPOCH, 1)

        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(attempt, stores))
        self.assertEqual(sum(bool(value) for value in results), 1)

    def test_out_of_order_counter_rejected(self):
        wire2 = seal_frame(self.hello, self.sender, 2)
        wire1 = seal_frame(self.hello, self.sender, 1)
        self.adapter.verify_and_admit(wire2, self.receiver)
        with self.assertRaises(Exception):
            self.adapter.verify_and_admit(wire1, self.receiver)

    def test_all_canonical_opcodes_round_trip(self):
        for opcode in sorted(codec.KNOWN_OPS):
            with self.subTest(opcode=opcode):
                inner = codec.encode(opcode, bytes(12))
                wire = seal_frame(inner, self.sender, opcode + 1)
                admitted = RP13EAdapter(
                    SQLiteReplayStore(str(Path(self.tmp.name) / f"op-{opcode}.sqlite3"))
                ).verify_and_admit(wire, self.receiver)
                self.assertEqual(admitted.inner_frame, inner)

    def test_unified_engine_uses_canonical_state_engine(self):
        engine = UnifiedRP13Engine(bytes(8))
        engine.register_protected_profile(PROFILE_RP13E, self.adapter)
        wire = seal_frame(self.hello, self.sender, 1)
        result = engine.process_frame(
            wire, now_ms=100, peer_context=self.receiver, profile=PROFILE_RP13E
        )
        self.assertTrue(result.accepted)
        self.assertIsNotNone(result.outcome)
        self.assertIn(1, engine.state.peers)

    def test_engine_rejects_bad_tag_without_mutating_state(self):
        engine = UnifiedRP13Engine(bytes(8))
        engine.register_protected_profile(PROFILE_RP13E, self.adapter)
        wire = bytearray(seal_frame(self.hello, self.sender, 1))
        wire[-1] ^= 0x01
        result = engine.process_frame(
            bytes(wire), now_ms=100, peer_context=self.receiver, profile=PROFILE_RP13E
        )
        self.assertFalse(result.accepted)
        self.assertEqual(result.reason, "protected_profile_rejected")
        self.assertEqual(engine.snapshot()["peer_table"], [])

    def test_authenticated_peer_cannot_claim_another_node_id(self):
        engine = UnifiedRP13Engine(bytes(8))
        engine.register_protected_profile(PROFILE_RP13E, self.adapter)
        forged_hello = codec.pack_hello(
            99, codec.CAP_WEB, codec.anchors_crc32(bytes(8)), 1
        )
        wire = seal_frame(forged_hello, self.sender, 1)
        result = engine.process_frame(
            wire, now_ms=100, peer_context=self.receiver, profile=PROFILE_RP13E
        )
        self.assertFalse(result.accepted)
        self.assertEqual(result.reason, "protected_sender_identity_mismatch")
        self.assertNotIn(99, engine.state.peers)

    def test_engine_marks_protected_mnp_authenticated(self):
        engine = UnifiedRP13Engine(bytes(8))
        engine.register_protected_profile(PROFILE_RP13E, self.adapter)
        wire = seal_frame(self.hello, self.sender, 1, mnp_bridge=0x21)
        result = engine.process_frame(
            wire, now_ms=100, peer_context=self.receiver, profile=PROFILE_RP13E
        )
        self.assertTrue(result.accepted)
        self.assertEqual(result.mnp["bridge"], 0x21)
        self.assertTrue(result.mnp["authenticated"])

    def test_protected_peer_cannot_select_v1(self):
        engine = UnifiedRP13Engine(bytes(8))
        result = engine.process_frame(
            self.hello, now_ms=100, peer_context=self.receiver, profile=PROFILE_RP13_V1
        )
        self.assertFalse(result.accepted)
        self.assertEqual(result.reason, "profile_below_peer_minimum")

    def test_missing_protected_adapter_fails_closed(self):
        engine = UnifiedRP13Engine(bytes(8))
        wire = seal_frame(self.hello, self.sender, 1)
        result = engine.process_frame(
            wire, now_ms=100, peer_context=self.receiver, profile=PROFILE_RP13E
        )
        self.assertFalse(result.accepted)
        self.assertEqual(result.reason, "protected_profile_not_installed")


if __name__ == "__main__":
    unittest.main()
