"""L-Web codex v1: one profile byte per item, translated into the RP13 runtime.

A carrier packet (Meshtastic port 256, LoRa link, hub socket, UDP, sound) holds a
codex batch:  [codex_version u8] then items until the end or a PAD byte.
Each item is   [profile u8][payload]   where the profile fixes the payload's length,
or for variable profiles  [profile u8][length u16 big-endian][payload].

Nothing is guessed from length or marker bytes: the profile byte names the codec,
and the codex table (codex.json) is the single versioned source of truth for
both Python and JavaScript. The wire formats themselves are never changed.

Trust first: decoding keeps every good item before a problem and reports the
problem; it never throws away a whole batch for one bad tail.
"""
from __future__ import annotations

import hashlib
import json
import pathlib
from dataclasses import dataclass, field
from typing import Any

HERE = pathlib.Path(__file__).resolve().parent
TABLE = json.loads((HERE / "codex.json").read_text())
VERSION = TABLE["version"]
PROFILES = {p["byte"]: p for p in TABLE["profiles"]}
BY_ID = {p["id"]: p for p in TABLE["profiles"]}


def digest(table: dict = TABLE) -> str:
    """First 8 hex of SHA-256 over the canonical table, so peers can compare codices."""
    canon = json.dumps(table, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(canon.encode()).hexdigest()[:8]


@dataclass
class Item:
    profile: str
    payload: bytes


@dataclass
class Decoded:
    version: int | None
    items: list[Item] = field(default_factory=list)
    error: str | None = None      # why decoding stopped early, if it did
    offset: int | None = None     # byte where it stopped


def encode(items: list[tuple[str, bytes]], *, pad_to: int | None = None) -> bytes:
    out = bytearray([VERSION])
    for pid, payload in items:
        p = BY_ID.get(pid)
        if p is None or p["kind"] in ("pad", "reserved"):
            raise ValueError(f"not an item profile: {pid}")
        payload = bytes(payload)
        out.append(p["byte"])
        if p["kind"] == "fixed":
            if len(payload) != p["length"]:
                raise ValueError(f"{pid} payload must be {p['length']} bytes")
        else:
            minimum = p.get("min_length", 1)
            if not minimum <= len(payload) <= p["max_length"]:
                raise ValueError(f"{pid} payload must be {minimum}..{p['max_length']} bytes")
            out += len(payload).to_bytes(2, "big")
        out += payload
    if pad_to is not None:
        if len(out) > pad_to:
            raise ValueError("batch is larger than pad_to")
        out += bytes(pad_to - len(out))
    return bytes(out)


def decode(batch: bytes) -> Decoded:
    b = bytes(batch)
    if not b:
        return Decoded(None, error="EMPTY", offset=0)
    if b[0] != VERSION:
        return Decoded(b[0], error="UNSUPPORTED_CODEX_VERSION", offset=0)
    d, i = Decoded(VERSION), 1
    while i < len(b):
        p = PROFILES.get(b[i])
        if p is None or p["kind"] == "reserved":
            d.error, d.offset = "UNKNOWN_PROFILE", i
            return d
        if p["kind"] == "pad":
            if any(b[i:]):
                d.error, d.offset = "NONZERO_AFTER_PAD", i
            return d
        if p["kind"] == "fixed":
            n, start = p["length"], i + 1
        else:
            if i + 3 > len(b):
                d.error, d.offset = "TRUNCATED", i
                return d
            n, start = int.from_bytes(b[i + 1:i + 3], "big"), i + 3
            minimum = p.get("min_length", 1)
            if not minimum <= n <= p["max_length"]:
                d.error, d.offset = "BAD_LENGTH", i
                return d
        if start + n > len(b):
            d.error, d.offset = "TRUNCATED", i
            return d
        d.items.append(Item(p["id"], b[start:start + n]))
        i = start + n
    return d


def dispatch(runtime: Any, batch: bytes, *, now_ms: int, peer_context: Any = None,
             transport: str | None = None, endpoint: Any = None, via: int = 0) -> dict:
    """Decode a batch and hand each item to the RP13 runtime.

    `runtime` is an LWebMapRuntime (or anything with process_frame(frame, now_ms=,
    peer_context=, profile=) and import_mnp(bundle, now_ms=)). RP-13 items go to the
    engine under the profile the codex names; MNP bundles go to the topology import.
    """
    d = decode(batch)
    results = []
    for it in d.items:
        p = BY_ID[it.profile]
        if p["route"] == "rp13":
            kwargs = {"now_ms": now_ms, "peer_context": peer_context, "profile": p["engine_profile"]}
            if transport is not None:
                kwargs.update(transport=transport, endpoint=endpoint, via=via)
            r = runtime.process_frame(it.payload, **kwargs)
            r = getattr(r, "engine_result", r)   # LWebMapRuntime wraps the engine's result
            results.append({"profile": it.profile, "accepted": bool(getattr(r, "accepted", False)),
                            "reason": getattr(r, "reason", None)})
        elif p["route"] == "mnp":
            try:
                bundle = json.loads(it.payload.decode("utf-8"))
            except (UnicodeDecodeError, json.JSONDecodeError):
                results.append({"profile": it.profile, "accepted": False, "reason": "mnp_not_json"})
                continue
            snap = runtime.import_mnp(bundle, now_ms=now_ms)
            mnp = snap.get("mnp", {}) if isinstance(snap, dict) else {}
            accepted = bool(mnp.get("accepted", False))
            results.append({"profile": it.profile, "accepted": accepted,
                            "reason": "imported" if accepted else str(mnp.get("reason") or "rejected"),
                            "counts": mnp.get("counts")})
    return {"codex": f"{TABLE['codex']}/{VERSION}", "digest": digest(), "results": results,
            "error": d.error, "offset": d.offset}
