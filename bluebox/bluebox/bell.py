"""Bell: ring the mesh for a sigil and always learn something.

A *sigil* is a 6-character fingerprint of a piece of content (Crockford base32 of its
SHA-256). It fits exactly in the 6-byte slug of RP-13 WEB_OPEN, so asking and answering
need no new opcodes, and anything that comes back can be checked against the sigil.

Every ring ends in one of three outcomes, and all three are evidence:
  HAVE    a node answered and the bytes hash back to the sigil
  NONE    a node answered "I don't have it" - we still hit that signal
  SILENT  a node we had heard (its bell beacon) said nothing before the deadline

Wire, all canonical RP-13 v1 frames admitted by the reference engine:
  beacon  HELLO(node) + WEB_OPEN(page=1, tpl=BELL, node, slug="BELL")
  ask     WEB_ACTION(page=1, btn=1, sender=asker, arg=sigil(6) + nonce(2))   [broadcast]
  answer  WEB_OPEN(page=P, tpl=REPLY, node, flags=status, slug=sigil), P = 2 + nonce % 253
          WEB_PATCH_EX(node, P, 1, "HAVE <len>" | "NONE")
          WEB_PATCH_EX(node, P, 2..k, 8 chars = 6 bytes of content, base64url)
A reply page carries at most 253 chunks = 1,518 bytes; bigger things are split into
parts, each with its own sigil, plus a manifest that lists them (a constellation).
"""
from __future__ import annotations

import base64
import hashlib
import random
from dataclasses import dataclass, field

try:
    from . import _VENDOR  # noqa: F401  (inside the bluebox package)
except ImportError:
    pass                     # standalone: rp13_codec / rp13_state_engine on sys.path
import rp13_codec as codec
from rp13_state_engine import StateEngine

TPL_BELL, TPL_REPLY = 0xB1, 0xB2
BELL_PAGE, ASK = 1, 1
CHUNK = 6
MAX_CHUNKS = 253
MAX_BYTES = CHUNK * MAX_CHUNKS                    # 1,518 bytes per sigil
_B32 = "0123456789ABCDEFGHJKMNPQRSTVWXYZ"           # Crockford: no I, L, O, U


def sigil(content: bytes) -> str:
    h = int.from_bytes(hashlib.sha256(content).digest()[:4], "big") >> 2   # 30 bits
    return "".join(_B32[(h >> (5 * i)) & 31] for i in range(5, -1, -1))


def is_sigil(s: str) -> bool:
    return len(s) == 6 and all(c in _B32 for c in s)


def constellation(content: bytes, part=MAX_BYTES - 64) -> tuple[str, dict[str, bytes]]:
    """Split content into parts; return (manifest sigil, {sigil: bytes}) including the manifest."""
    parts = [content[i:i + part] for i in range(0, len(content), part)] or [b""]
    store = {sigil(p): p for p in parts}
    manifest = ("BXC1 " + str(len(content)) + " " + " ".join(sigil(p) for p in parts)).encode()
    if len(manifest) > MAX_BYTES:
        raise ValueError("content too large for one manifest")
    store[sigil(manifest)] = manifest
    return sigil(manifest), store


def _engine() -> StateEngine:
    e = StateEngine(codec.pack_anchor(0, 0))
    e.register_template(TPL_BELL, slots=(1,), actions=(ASK,))
    e.register_template(TPL_REPLY, slots=tuple(range(1, 255)))
    return e


def reply_page(nonce: int) -> int:
    return 2 + nonce % 253


class Responder:
    """An automatic node. Answers every ring: HAVE with the bytes, or NONE."""

    def __init__(self, node_id: int, store: dict[str, bytes] | None = None, *, mute=False):
        self.node_id, self.store, self.mute = node_id, dict(store or {}), mute
        self.inbox = _engine()
        self.inbox.apply(self.beacon()[1], 0)          # its own bell page, so asks are admitted
        self.answered = 0

    def offer(self, content: bytes) -> str:
        if len(content) > MAX_BYTES:
            raise ValueError("split it with constellation() first")
        s = sigil(content); self.store[s] = content; return s

    def beacon(self, count: int = 0) -> list[bytes]:
        # count varies uptime/theme so repeated beacons aren't collapsed by mesh dedup
        return [codec.pack_hello(self.node_id, codec.CAP_WEB, 0, count & 0xFFFFFFFF),
                codec.pack_web_open(BELL_PAGE, TPL_BELL, self.node_id, count & 0xFF, 0, "BELL")]

    def hear(self, frame: bytes, now_ms: int) -> list[bytes]:
        # The inbox holds only this node's own bell page, so other bells can't make an ask ambiguous.
        if len(frame) != codec.FRAME_SIZE or frame[0] & 0x3F != codec.OP_WEB_ACTION:
            return []
        self.inbox.apply(self.beacon()[1], now_ms)       # keep its own page lease fresh
        r = self.inbox.apply(frame, now_ms)
        if not r.applied or r.opcode != codec.OP_WEB_ACTION or r.value["action_id"] != ASK:
            return []
        if r.value["sender_id"] == self.node_id or self.mute:
            return []
        args = bytes(r.value["args"])
        s, nonce = args[:6].decode("ascii", "replace"), int.from_bytes(args[6:8], "big")
        if not is_sigil(s):
            return []
        page = reply_page(nonce)
        data = self.store.get(s)
        self.answered += 1
        if data is None:
            return [codec.pack_web_open(page, TPL_REPLY, self.node_id, 0, 0, s),
                    codec.pack_web_patch_ex(self.node_id, page, 1, "NONE")]
        chunks = [data[i:i + CHUNK] for i in range(0, len(data), CHUNK)]
        out = [codec.pack_web_open(page, TPL_REPLY, self.node_id, 0, 1, s),
               codec.pack_web_patch_ex(self.node_id, page, 1, f"HAVE{len(data)}")]
        for k, c in enumerate(chunks):
            out.append(codec.pack_web_patch_ex(self.node_id, page, 2 + k,
                                               base64.urlsafe_b64encode(c).decode().rstrip("=")))
        return out


@dataclass
class Ring:
    sigil: str
    nonce: int
    asked_at_ms: int
    deadline_ms: int
    heard: set = field(default_factory=set)         # nodes whose beacon we had seen
    outcomes: dict = field(default_factory=dict)    # node -> HAVE | NONE | SILENT | BAD
    content: bytes | None = None


class Asker:
    def __init__(self, node_id: int, *, rng=None):
        self.node_id = node_id
        self.engine = _engine()
        self.rng = rng or random.Random()
        self.known: dict[int, int] = {}            # node -> last beacon ms
        self.rings: dict[int, Ring] = {}

    def ring(self, s: str, now_ms: int, wait_ms: int = 3000) -> bytes:
        if not is_sigil(s):
            raise ValueError("not a sigil")
        nonce = self.rng.randrange(0, 65536)
        self.rings[nonce] = Ring(s, nonce, now_ms, now_ms + wait_ms,
                                 heard={n for n in self.known if n != self.node_id})
        return codec.pack_web_action(BELL_PAGE, ASK, self.node_id, s.encode() + nonce.to_bytes(2, "big"))

    def hear(self, frame: bytes, now_ms: int):
        r = self.engine.apply(frame, now_ms)
        if not r.applied:
            return r
        if r.opcode == codec.OP_WEB_OPEN and r.page_id == BELL_PAGE:
            self.known[r.node_id] = now_ms
        return r

    def settle(self, now_ms: int, *, force=False) -> list[Ring]:
        """Read answers out of the engine's admitted pages; close rings past their deadline."""
        done = []
        for nonce, ring in list(self.rings.items()):
            page = reply_page(nonce)
            for (node, pid), entry in list(self.engine.pages.items()):
                if pid != page or entry.template_id != TPL_REPLY or node in ring.outcomes:
                    continue
                if entry.expires_at_ms < ring.asked_at_ms + self.engine.page_lease_ms:
                    continue                                 # a page from before this ring
                status = entry.slots.get(1)
                if status == "NONE":
                    ring.outcomes[node] = "NONE"
                elif isinstance(status, str) and status.startswith("HAVE"):
                    n = int(status[4:] or 0)
                    need = (n + CHUNK - 1) // CHUNK
                    if all(2 + k in entry.slots for k in range(need)):
                        raw = b"".join(base64.urlsafe_b64decode(entry.slots[2 + k] + "=" * (-len(entry.slots[2 + k]) % 4))
                                       for k in range(need))[:n]
                        if sigil(raw) == ring.sigil:
                            ring.outcomes[node] = "HAVE"; ring.content = ring.content or raw
                        else:
                            ring.outcomes[node] = "BAD"     # bytes don't match: never trusted
            if force or now_ms >= ring.deadline_ms:
                for n in ring.heard - set(ring.outcomes):
                    ring.outcomes[n] = "SILENT"
                done.append(self.rings.pop(nonce))
        return done


class Air:
    """A shared broadcast medium for simulations and tests (optionally lossy)."""

    def __init__(self, loss=0.0, seed=1):
        self.nodes, self.loss, self.rng, self.log = [], loss, random.Random(seed), []

    def join(self, node):
        self.nodes.append(node); return node

    def send(self, frames, now_ms, sender=None):
        queue = [(f, sender) for f in frames]
        while queue:
            f, src = queue.pop(0)
            self.log.append((now_ms, src.node_id if src else None, f.hex()))
            for n in self.nodes:
                if n is src or self.rng.random() < self.loss:
                    continue
                out = n.hear(f, now_ms)
                if isinstance(out, list) and out:
                    queue.extend((g, n) for g in out)
