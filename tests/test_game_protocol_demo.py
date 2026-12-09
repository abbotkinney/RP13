import contextlib
import io
import json
import unittest
from pathlib import Path

import rp13_codec as codec
from atom_dictionary import AtomDictionary
from game_protocol_demo import (
    GAME_TEMPLATE, HOST_NODE, SHARED_PAGE, SLOT_GEO_EVENT,
    SLOT_PLAYER_EVENT, build_receiver, admitted,
)
from game_state_engine import GameStateEngine
from rp13_state_engine import ApplyResult


class GameProtocolDemoTests(unittest.TestCase):
    def test_two_players_and_geocache_use_only_existing_13_byte_opcodes(self):
        receiver, game, dictionary = build_receiver()
        open_frame = codec.pack_web_open(SHARED_PAGE, GAME_TEMPLATE, HOST_NODE, 0, 0, "game")
        self.assertEqual(len(open_frame), 13)
        self.assertEqual(admitted(receiver, open_frame, 1000, "open").opcode, codec.OP_WEB_OPEN)

        for sender, action, atom, entity in (
            (1, 1, "PLAYER_RUNNING_NORTH", "player-1"),
            (2, 2, "PLAYER_RUNNING_SOUTH", "player-2"),
        ):
            action_frame = codec.pack_web_action(SHARED_PAGE, action, sender)
            self.assertEqual(len(action_frame), 13)
            result = admitted(receiver, action_frame, 1010 + sender, "action")
            self.assertEqual(result.value["sender_id"], sender)
            payload = dictionary.encode_slot([atom])
            patch = codec.encode(codec.OP_WEB_PATCH_EX,
                HOST_NODE.to_bytes(2, "big") + bytes((SHARED_PAGE, SLOT_PLAYER_EVENT)) + payload)
            self.assertEqual(len(patch), 13)
            outcome = admitted(receiver, patch, 1020 + sender, "patch")
            self.assertEqual(game.apply_bundle(outcome.value, entity_id=entity).status, "APPLIED")

        cache_payload = dictionary.encode_slot(["CACHE_DISCOVERED"])
        cache_frame = codec.encode(codec.OP_WEB_PATCH_EX,
            HOST_NODE.to_bytes(2, "big") + bytes((SHARED_PAGE, SLOT_GEO_EVENT)) + cache_payload)
        self.assertEqual(len(cache_frame), 13)
        cache_outcome = admitted(receiver, cache_frame, 1030, "cache")
        self.assertEqual(game.apply_bundle(cache_outcome.value).status, "APPLIED")
        game.step(5)
        self.assertEqual(game.entities["player-1"]["y_mm"], -200)
        self.assertEqual(game.entities["player-2"]["y_mm"], 200)
        self.assertTrue(game.entities["cache-001"]["discovered"])

    def test_rejected_patch_never_reaches_game_state(self):
        receiver, game, dictionary = build_receiver()
        open_frame = codec.pack_web_open(SHARED_PAGE, GAME_TEMPLATE, HOST_NODE, 0, 0, "game")
        admitted(receiver, open_frame, 1000, "open")
        before = game.snapshot()
        bad_payload = bytes.fromhex("ff02000100000000")  # mismatched dictionary version
        bad_frame = codec.encode(codec.OP_WEB_PATCH_EX,
            HOST_NODE.to_bytes(2, "big") + bytes((SHARED_PAGE, SLOT_PLAYER_EVENT)) + bad_payload)
        outcome = receiver.apply_frame(bad_frame, 1010)
        self.assertEqual(outcome.reason, ApplyResult.DROP_PREREQ_MISMATCH)
        self.assertEqual(game.snapshot(), before)

    def test_expired_page_blocks_patch_before_application_mutation(self):
        receiver, game, dictionary = build_receiver()
        receiver.page_lease_ms = 10
        opened = codec.pack_web_open(SHARED_PAGE, GAME_TEMPLATE, HOST_NODE, 0, 0, "game")
        admitted(receiver, opened, 1000, "open")
        payload = dictionary.encode_slot(["CACHE_DISCOVERED"])
        frame = codec.encode(codec.OP_WEB_PATCH_EX,
            HOST_NODE.to_bytes(2, "big") + bytes((SHARED_PAGE, SLOT_GEO_EVENT)) + payload)
        before = game.snapshot()
        outcome = receiver.apply_frame(frame, 1011)
        self.assertEqual(outcome.reason, ApplyResult.DROP_EXPIRED_LEASE)
        self.assertEqual(game.snapshot(), before)


if __name__ == "__main__":
    unittest.main()
