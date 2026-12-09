"""End-to-end two-player + geocache demo through RP-13 admission.

Run: python game_protocol_demo.py
This is an in-process protocol demonstration, not a radio/network benchmark.
"""
from __future__ import annotations

import json
from pathlib import Path

import rp13_codec as codec
from atom_dictionary import AtomDictionary
from game_state_engine import GameStateEngine
from rp13_state_engine import ApplyResult, StateEngine


ROOT = Path(__file__).resolve().parent
HOST_NODE = 100
SHARED_PAGE = 10
GAME_TEMPLATE = 10
SLOT_PLAYER_EVENT = 1
SLOT_GEO_EVENT = 2
PLAYER_BY_NODE = {1: "player-1", 2: "player-2"}
ACTION_TO_EVENT = {1: "PLAYER_RUNNING_NORTH", 2: "PLAYER_RUNNING_SOUTH"}


def build_receiver():
    manifest = json.loads((ROOT / "game_profile_v1.json").read_text(encoding="utf-8"))
    game = GameStateEngine(manifest)
    atom_names = list(manifest["state_bundles"])
    dictionary, _ = AtomDictionary.compile(atom_names, version=1)
    receiver = StateEngine(codec.pack_anchor(340000000, -1184000000))
    receiver.register_dictionary("game-v1", dictionary)
    receiver.register_template(
        GAME_TEMPLATE, slots={SLOT_PLAYER_EVENT, SLOT_GEO_EVENT},
        actions={1, 2}, slot_encodings={
            SLOT_PLAYER_EVENT: "atom-sentinel-v1",
            SLOT_GEO_EVENT: "atom-sentinel-v1",
        }, dictionary_id="game-v1",
    )
    return receiver, game, dictionary


def admitted(receiver, frame: bytes, now_ms: int, label: str, *,
             transport_peer_id: int, transport_role: str = "peer",
             authorized_hosts: set[int] | None = None):
    """Apply the external Identity Gate before receiver prerequisites/lease.

    The identity assertion is simulated by this in-process demo. A real
    adapter must populate these values from authenticated transport context.
    """
    if len(frame) != codec.FRAME_SIZE:
        raise AssertionError(f"{label}: frame is not 13 bytes")
    decoded = codec.decode(frame)
    if decoded is None:
        raise RuntimeError(f"{label}: malformed/unsupported frame")
    if decoded["opcode"] == codec.OP_WEB_OPEN:
        if transport_peer_id != decoded["node_id"]:
            raise RuntimeError(f"{label}: transport identity does not own WEB_OPEN host")
    elif decoded["opcode"] == codec.OP_WEB_ACTION:
        if transport_peer_id != decoded["sender_id"]:
            raise RuntimeError(f"{label}: transport identity does not match WEB_ACTION sender")
    elif decoded["opcode"] == codec.OP_WEB_PATCH_EX:
        if transport_role not in ("host", "gateway") or decoded["node_id"] not in (authorized_hosts or set()):
            raise RuntimeError(f"{label}: transport identity is not authorized for target host")
    outcome = receiver.apply_frame(frame, now_ms)
    if outcome.reason is not ApplyResult.APPLIED:
        raise RuntimeError(f"{label} rejected: {outcome.reason.value} {outcome.detail}")
    return outcome


def main():
    receiver, game, dictionary = build_receiver()
    transcript = []

    # Host advertises the shared game surface.
    open_frame = codec.pack_web_open(SHARED_PAGE, GAME_TEMPLATE, HOST_NODE, 0, 0, "game")
    admitted(receiver, open_frame, 1000, "WEB_OPEN", transport_peer_id=HOST_NODE)
    transcript.append({"direction": "host->receivers", "opcode": "WEB_OPEN",
                       "hex": open_frame.hex(), "bytes": len(open_frame)})

    # Two players send explicit verbs. Each action is admitted before it is
    # translated into a host-authored authoritative atom patch.
    actions = [(1, 1), (2, 2)]
    now = 1010
    for sender_id, action_id in actions:
        action_frame = codec.pack_web_action(SHARED_PAGE, action_id, sender_id)
        action_outcome = admitted(receiver, action_frame, now, "WEB_ACTION", transport_peer_id=sender_id)
        action_value = action_outcome.value
        admitted_sender = action_value["sender_id"]
        admitted_action = action_value["action_id"]
        if admitted_sender not in PLAYER_BY_NODE or admitted_action not in ACTION_TO_EVENT:
            raise RuntimeError("admitted action has no local player/action binding")
        entity_id = PLAYER_BY_NODE[admitted_sender]
        atom_name = ACTION_TO_EVENT[admitted_action]
        transcript.append({"direction": f"player-{admitted_sender}->host",
                           "opcode": "WEB_ACTION", "hex": action_frame.hex(),
                           "bytes": len(action_frame), "admitted": action_outcome.reason.value,
                           "action_id": admitted_action, "entity_id": entity_id})

        atom_payload = dictionary.encode_slot([atom_name])
        patch_frame = codec.encode(
            codec.OP_WEB_PATCH_EX,
            HOST_NODE.to_bytes(2, "big") + bytes((SHARED_PAGE, SLOT_PLAYER_EVENT)) + atom_payload,
        )
        patch_outcome = admitted(receiver, patch_frame, now + 1, "WEB_PATCH_EX", transport_peer_id=HOST_NODE, transport_role="host", authorized_hosts={HOST_NODE})
        # The local application only consumes an atom after the RP-13 receiver
        # has accepted the corresponding frame.
        game_result = game.apply_bundle(patch_outcome.value, entity_id=entity_id)
        if game_result.status != "APPLIED":
            raise RuntimeError(f"game event rejected: {game_result}")
        transcript.append({"direction": "host->players", "opcode": "WEB_PATCH_EX",
                           "hex": patch_frame.hex(), "bytes": len(patch_frame),
                           "decoded_atom": patch_outcome.value,
                           "game_result": game_result.status})
        now += 10

    # A geocache discovery is another independent, host-attributed atom patch.
    geo_payload = dictionary.encode_slot(["CACHE_DISCOVERED"])
    geo_frame = codec.encode(
        codec.OP_WEB_PATCH_EX,
        HOST_NODE.to_bytes(2, "big") + bytes((SHARED_PAGE, SLOT_GEO_EVENT)) + geo_payload,
    )
    geo_outcome = admitted(receiver, geo_frame, now, "WEB_PATCH_EX geocache", transport_peer_id=HOST_NODE, transport_role="host", authorized_hosts={HOST_NODE})
    geo_result = game.apply_bundle(geo_outcome.value)
    if geo_result.status != "APPLIED":
        raise RuntimeError(f"geocache event rejected: {geo_result}")
    transcript.append({"direction": "host->players", "opcode": "WEB_PATCH_EX",
                       "hex": geo_frame.hex(), "bytes": len(geo_frame),
                       "decoded_atom": geo_outcome.value, "game_result": geo_result.status})

    game.step(5)
    print(json.dumps({
        "demo": "two-player location game + geocache overlay",
        "transport": "in-process frame exchange; no physical transport exercised",
        "frame_size_bytes": codec.FRAME_SIZE,
        "opcodes_used": ["0x20 WEB_OPEN", "0x22 WEB_ACTION", "0x23 WEB_PATCH_EX"],
        "frames_total": len(transcript),
        "all_frames_exactly_13_bytes": all(item["bytes"] == 13 for item in transcript),
        "transcript": transcript,
        "game_state_after_5_local_ticks": game.snapshot(),
        "receiver_directory": receiver.state_digest()["web_directory"],
        "identity_gate": "simulated transport-authenticated peer/role assertions; production adapters must supply real trusted context", 
        "note": "Each frame independently passed the external identity check and StateEngine prerequisites/lease checks. No chunking, sequence numbers, or reassembly.",
    }, indent=2))


if __name__ == "__main__":
    main()
