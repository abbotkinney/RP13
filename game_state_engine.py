"""Deterministic local RP-13 Game Profile v1 state engine.

This is an application layer. It does not parse or emit wire frames and cannot
bypass RP-13 receiver admission. Pass only already-admitted outcomes to the
adapter method; use apply_bundle() for prevalidated local atom events.
"""
from __future__ import annotations

from copy import deepcopy
from dataclasses import dataclass
import json
from pathlib import Path
from typing import Any


ALLOWED_SLOTS = {"x_mm", "y_mm", "vx_mm_per_tick", "vy_mm_per_tick", "score", "proximity_band", "discovered", "owner"}


class GameProfileError(ValueError):
    pass


@dataclass(frozen=True)
class GameEventResult:
    status: str
    event: str
    effects_applied: int = 0
    detail: str = ""


class GameStateEngine:
    def __init__(self, manifest: dict[str, Any]):
        self.manifest = deepcopy(manifest)
        self._validate_manifest()
        self.entities = {
            item["entity_id"]: deepcopy(item["initial"])
            for item in self.manifest["entities"]
        }
        self.entity_meta = {item["entity_id"]: item for item in self.manifest["entities"]}
        self.bundles = self.manifest["state_bundles"]
        self.sim = self.manifest["simulation"]
        self.tick = 0
        self._ticks_since_correction = 0

    @classmethod
    def from_file(cls, path: str | Path) -> "GameStateEngine":
        with open(path, "r", encoding="utf-8") as stream:
            return cls(json.load(stream))

    def _validate_manifest(self) -> None:
        m = self.manifest
        required = {"schema_version", "profile_id", "frame_size", "required_opcodes",
                    "dictionaries", "templates", "entities", "state_bundles", "simulation"}
        if not isinstance(m, dict) or not required.issubset(m):
            raise GameProfileError("manifest is missing required top-level fields")
        if m["schema_version"] != 1 or m["frame_size"] != 13:
            raise GameProfileError("unsupported profile schema or frame size")
        if m["required_opcodes"] != ["WEB_OPEN", "WEB_ACTION", "WEB_PATCH_EX"]:
            raise GameProfileError("v1 profile requires the existing three LWeb13 opcodes")
        templates = {t["template_id"]: t for t in m["templates"]}
        if len(templates) != len(m["templates"]):
            raise GameProfileError("duplicate template_id")
        for template in m["templates"]:
            if any(not isinstance(x, int) or not 1 <= x <= 255 for x in template.get("slots", [])):
                raise GameProfileError("template slots must be u8 IDs in 1..255")
            if any(not isinstance(x, int) or not 1 <= x <= 255 for x in template.get("actions", [])):
                raise GameProfileError("template actions must be u8 IDs in 1..255")
        dictionary_ids = set()
        for dictionary in m["dictionaries"]:
            if dictionary.get("id") in dictionary_ids or not isinstance(dictionary.get("version"), int) or not 1 <= dictionary["version"] <= 255:
                raise GameProfileError("duplicate dictionary or invalid dictionary version")
            dictionary_ids.add(dictionary.get("id"))
        if not {"base", "atoms_game", "atoms_geo", "atoms_action"}.issubset(dictionary_ids):
            raise GameProfileError("base/game/geo/action dictionaries must be declared")
        entity_ids = set()
        for entity in m["entities"]:
            eid = entity["entity_id"]
            if eid in entity_ids or entity["template_id"] not in templates:
                raise GameProfileError("duplicate entity or missing template binding")
            entity_ids.add(eid)
            if not 1 <= entity["page_id"] <= 255:
                raise GameProfileError("page_id must be in 1..255")
            if not isinstance(entity["initial"], dict) or not entity["initial"]:
                raise GameProfileError("entity initial state must be a non-empty object")
            if not set(entity["initial"]).issubset(ALLOWED_SLOTS):
                raise GameProfileError("entity initial state contains an unsupported slot")
        for name, effects in m["state_bundles"].items():
            if not isinstance(name, str) or not isinstance(effects, list) or not effects:
                raise GameProfileError("each state bundle must be a named non-empty effect list")
            for effect in effects:
                if effect.get("op") not in ("set_slot", "increment_score"):
                    raise GameProfileError("unsupported state bundle operation")
                if effect.get("slot", "score") not in ALLOWED_SLOTS:
                    raise GameProfileError("unsupported slot in state bundle")
        sim = m["simulation"]
        for key in ("tick_ms", "max_abs_velocity_mm_per_tick", "max_abs_position_mm", "max_prediction_ticks"):
            if not isinstance(sim.get(key), int) or sim[key] <= 0:
                raise GameProfileError(f"simulation.{key} must be a positive integer")

    def _resolve(self, value: str, actor: str | None, event_entity: str | None) -> str:
        if value == "$actor":
            if actor is None:
                raise GameProfileError("bundle requires actor entity")
            return actor
        if value == "$event":
            if event_entity is None:
                raise GameProfileError("bundle requires event entity")
            return event_entity
        return value

    def apply_bundle(self, atom_name: str, *, entity_id: str | None = None,
                     actor_id: str | None = None, optional: bool = False) -> GameEventResult:
        effects = self.bundles.get(atom_name)
        if effects is None:
            return GameEventResult("IGNORED_UNKNOWN_OPTIONAL" if optional else "DROP_PREREQ_MISMATCH",
                                   atom_name, detail="unknown application atom")
        # Stage against a private copy. No mutation occurs until every effect validates.
        staged = deepcopy(self.entities)
        try:
            for effect in effects:
                target = self._resolve(effect.get("entity", ""), actor_id, entity_id)
                if target not in staged:
                    raise GameProfileError(f"unknown target entity: {target}")
                state = staged[target]
                slot = effect.get("slot", "score")
                if slot not in state:
                    raise GameProfileError(f"target {target} has no declared slot {slot}")
                if effect["op"] == "set_slot":
                    value = effect.get("value")
                    if isinstance(value, str) and value in ("$actor", "$event"):
                        value = self._resolve(value, actor_id, entity_id)
                    if slot in ("x_mm", "y_mm", "vx_mm_per_tick", "vy_mm_per_tick", "score", "proximity_band"):
                        if not isinstance(value, int) or isinstance(value, bool):
                            raise GameProfileError(f"{slot} requires an integer")
                    elif slot == "discovered" and not isinstance(value, bool):
                        raise GameProfileError("discovered requires a boolean")
                    elif slot == "owner" and not isinstance(value, str):
                        raise GameProfileError("owner requires a string")
                    if slot in ("vx_mm_per_tick", "vy_mm_per_tick") and abs(value) > self.sim["max_abs_velocity_mm_per_tick"]:
                        raise GameProfileError("velocity outside configured bound")
                    if slot in ("x_mm", "y_mm") and abs(value) > self.sim["max_abs_position_mm"]:
                        raise GameProfileError("position outside configured bound")
                    state[slot] = value
                elif effect["op"] == "increment_score":
                    amount = effect.get("amount")
                    if not isinstance(amount, int) or isinstance(amount, bool) or not -1000 <= amount <= 1000:
                        raise GameProfileError("score increment outside bounds")
                    state["score"] += amount
                    if not -1_000_000 <= state["score"] <= 1_000_000:
                        raise GameProfileError("score outside bounds")
            # Commit only after every operation has validated.
            self.entities = staged
        except (KeyError, TypeError, GameProfileError) as exc:
            return GameEventResult("REJECTED_ATOMIC", atom_name, detail=str(exc))
        return GameEventResult("APPLIED", atom_name, len(effects))

    def apply_correction(self, entity_id: str, values: dict[str, Any]) -> None:
        """Apply a locally admitted authoritative correction after full validation."""
        if entity_id not in self.entities or not isinstance(values, dict) or not values:
            raise GameProfileError("unknown entity or empty correction")
        staged = deepcopy(self.entities[entity_id])
        for slot, value in values.items():
            if slot not in staged:
                raise GameProfileError(f"undeclared correction slot: {slot}")
            if slot in ("x_mm", "y_mm", "vx_mm_per_tick", "vy_mm_per_tick", "score", "proximity_band"):
                if not isinstance(value, int) or isinstance(value, bool):
                    raise GameProfileError(f"{slot} requires an integer")
            elif slot == "discovered" and not isinstance(value, bool):
                raise GameProfileError("discovered requires a boolean")
            elif slot == "owner" and not isinstance(value, str):
                raise GameProfileError("owner requires a string")
            if slot in ("vx_mm_per_tick", "vy_mm_per_tick") and abs(value) > self.sim["max_abs_velocity_mm_per_tick"]:
                raise GameProfileError("velocity outside configured bound")
            if slot in ("x_mm", "y_mm") and abs(value) > self.sim["max_abs_position_mm"]:
                raise GameProfileError("position outside configured bound")
            staged[slot] = value
        self.entities[entity_id] = staged
        self._ticks_since_correction = 0

    def apply_admitted_patch(self, outcome, entity_id: str, slot_name: str) -> bool:
        """Bridge from StateEngine outcome; refuses anything except APPLIED."""
        if getattr(getattr(outcome, "reason", None), "value", None) != "APPLIED":
            return False
        self.apply_correction(entity_id, {slot_name: outcome.value})
        return True

    def step(self, ticks: int = 1) -> None:
        """Advance bounded integer movement by a deterministic number of ticks."""
        if (not isinstance(ticks, int) or isinstance(ticks, bool) or ticks < 0
                or self._ticks_since_correction + ticks > self.sim["max_prediction_ticks"]):
            raise GameProfileError("prediction horizon exceeded; apply an authoritative correction")
        limit_v = self.sim["max_abs_velocity_mm_per_tick"]
        limit_p = self.sim["max_abs_position_mm"]
        for _ in range(ticks):
            for state in self.entities.values():
                if "x_mm" not in state or "y_mm" not in state:
                    continue
                vx, vy = state.get("vx_mm_per_tick", 0), state.get("vy_mm_per_tick", 0)
                if abs(vx) > limit_v or abs(vy) > limit_v:
                    raise GameProfileError("velocity outside configured bound")
                state["x_mm"] = max(-limit_p, min(limit_p, state["x_mm"] + vx))
                state["y_mm"] = max(-limit_p, min(limit_p, state["y_mm"] + vy))
            self.tick += 1
            self._ticks_since_correction += 1

    def snapshot(self) -> dict[str, Any]:
        return {"tick": self.tick, "entities": deepcopy(self.entities)}
