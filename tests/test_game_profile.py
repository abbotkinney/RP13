import copy
import json
import unittest
from pathlib import Path

from game_state_engine import GameProfileError, GameStateEngine

ROOT = Path(__file__).resolve().parents[1]
MANIFEST = json.loads((ROOT / "game_profile_v1.json").read_text(encoding="utf-8"))


class GameProfileTests(unittest.TestCase):
    def setUp(self):
        self.engine = GameStateEngine(MANIFEST)

    def test_profile_preserves_frame_and_opcode_contract(self):
        self.assertEqual(MANIFEST["frame_size"], 13)
        self.assertEqual(MANIFEST["required_opcodes"], ["WEB_OPEN", "WEB_ACTION", "WEB_PATCH_EX"])
        self.assertEqual(MANIFEST["schema_version"], 1)

    def test_unknown_optional_atom_is_ignored_without_mutation(self):
        before = self.engine.snapshot()
        result = self.engine.apply_bundle("FUTURE_OPTIONAL_EVENT", entity_id="player-1", optional=True)
        self.assertEqual(result.status, "IGNORED_UNKNOWN_OPTIONAL")
        self.assertEqual(self.engine.snapshot(), before)

    def test_unknown_required_atom_is_rejected_without_mutation(self):
        before = self.engine.snapshot()
        result = self.engine.apply_bundle("FUTURE_REQUIRED_STATE", entity_id="player-1")
        self.assertEqual(result.status, "DROP_PREREQ_MISMATCH")
        self.assertEqual(self.engine.snapshot(), before)

    def test_bundle_effects_commit_as_one_atomic_change(self):
        bad = copy.deepcopy(MANIFEST)
        bad["state_bundles"]["BROKEN_BUNDLE"] = [
            {"op": "set_slot", "entity": "$event", "slot": "score", "value": 5},
            {"op": "set_slot", "entity": "missing-entity", "slot": "score", "value": 9}
        ]
        engine = GameStateEngine(bad)
        before = engine.snapshot()
        result = engine.apply_bundle("BROKEN_BUNDLE", entity_id="player-1")
        self.assertEqual(result.status, "REJECTED_ATOMIC")
        self.assertEqual(engine.snapshot(), before)

    def test_cache_discovery_and_claim_bundle(self):
        self.assertEqual(self.engine.apply_bundle("CACHE_DISCOVERED").status, "APPLIED")
        self.assertTrue(self.engine.entities["cache-001"]["discovered"])
        self.assertEqual(self.engine.apply_bundle("CACHE_CLAIMED", actor_id="player-1").status, "APPLIED")
        self.assertEqual(self.engine.entities["cache-001"]["owner"], "player-1")
        self.assertEqual(self.engine.entities["player-1"]["score"], 1)

    def test_fixed_step_is_deterministic_and_bounded(self):
        self.engine.apply_bundle("PLAYER_RUNNING_NORTH", entity_id="player-1")
        self.engine.step(5)
        self.assertEqual(self.engine.entities["player-1"]["y_mm"], -200)
        with self.assertRaises(GameProfileError):
            self.engine.step(21)

    def test_prediction_horizon_is_cumulative_until_authoritative_correction(self):
        self.engine.step(20)
        with self.assertRaises(GameProfileError):
            self.engine.step(1)
        self.engine.apply_correction("player-1", {"x_mm": 25})
        self.engine.step(1)
        self.assertEqual(self.engine.entities["player-1"]["x_mm"], 25)

    def test_correction_requires_declared_slot_and_valid_value(self):
        with self.assertRaises(GameProfileError):
            self.engine.apply_correction("player-1", {"not_a_slot": 1})
        with self.assertRaises(GameProfileError):
            self.engine.apply_correction("player-1", {"x_mm": "north"})

    def test_admitted_patch_adapter_rejects_non_applied_outcomes(self):
        class Outcome:
            class Reason:
                value = "DROP_PREREQ_MISMATCH"
            reason = Reason()
            value = 123
        self.assertFalse(self.engine.apply_admitted_patch(Outcome(), "player-1", "x_mm"))


if __name__ == "__main__":
    unittest.main()
