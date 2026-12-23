"""Authenticated RP13 protected profile admission.

Profile 0xE1 is an outer envelope around the unchanged 13-byte RP13 frame.
An optional MNP bridge byte is encrypted with that frame. This module is an
experimental implementation pending independent cryptographic review.

Wire format (network byte order):
    magic[1] | key_epoch[4] | counter[8] | ciphertext[13 or 14] | tag[16]

Cipher: IETF ChaCha20-Poly1305 (RFC 8439).
Nonce: key_epoch_u32 || counter_u64. Keys MUST be unique per direction and
must never be reused for another sender/receiver pair.
"""
from __future__ import annotations

from dataclasses import dataclass
import sqlite3
import threading
from contextlib import closing
from pathlib import Path
from typing import Protocol

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import ChaCha20Poly1305

import rp13_codec as codec

PROFILE_MAGIC = 0xE1
PROFILE_NAME = "rp13e"
KEY_SIZE = 32
NONCE_SIZE = 12
TAG_SIZE = 16
HEADER_SIZE = 13
MIN_WIRE_SIZE = HEADER_SIZE + codec.FRAME_SIZE + TAG_SIZE
MNP_WIRE_SIZE = HEADER_SIZE + codec.MNP_FRAME_SIZE + TAG_SIZE
MAX_COUNTER = (1 << 64) - 1
MAX_EPOCH = (1 << 32) - 1
_AAD_DOMAIN = b"RP13E-CHACHA20-POLY1305-v0.1"
_KNOWN_MNP_VERBS = {
    codec.MNP_LOCAL, codec.MNP_PRESENCE, codec.MNP_CAPABILITY,
    codec.MNP_INTENT, codec.MNP_NEGOTIATE, codec.MNP_EXECUTE,
    codec.MNP_NAT_PUNCH, codec.MNP_WG_ROTATE,
}


def _valid_node_id(value: int) -> bool:
    return isinstance(value, int) and 1 <= value <= 0xFFFE


@dataclass(frozen=True)
class ProtectedSession:
    """Trusted, locally provisioned directional peer session.

    The key must be a unique 32-byte sender->receiver key. Do not populate this
    object from untrusted frame fields or caller-controlled network metadata.
    """
    peer_id: int
    local_id: int
    key: bytes
    key_epoch: int
    minimum_profile: str = PROFILE_NAME
    active: bool = True

    def __post_init__(self) -> None:
        if not _valid_node_id(self.peer_id) or not _valid_node_id(self.local_id):
            raise ValueError("peer_id and local_id must be non-reserved node IDs")
        if self.peer_id == self.local_id:
            raise ValueError("peer_id and local_id must differ")
        if not isinstance(self.key, bytes) or len(self.key) != KEY_SIZE:
            raise ValueError("session key must be exactly 32 bytes")
        if not 0 <= self.key_epoch <= MAX_EPOCH:
            raise ValueError("key_epoch must fit u32")
        if self.minimum_profile != PROFILE_NAME:
            raise ValueError("protected sessions must require rp13e")


@dataclass(frozen=True)
class AuthenticatedFrame:
    peer_id: int
    local_id: int
    key_epoch: int
    counter: int
    inner_frame: bytes
    mnp: dict | None


class ReplayStore(Protocol):
    def accept(self, receiver_id: int, peer_id: int,
               key_epoch: int, counter: int) -> bool:
        """Atomically reserve a strictly increasing counter."""


class SQLiteSendCounterStore:
    """Durable, concurrency-safe nonce counter allocator for one-way sessions."""

    def __init__(self, database_path: str | Path):
        self.database_path = str(database_path)
        Path(self.database_path).parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        with closing(self._connect()) as db:
            db.execute("""
                CREATE TABLE IF NOT EXISTS rp13e_tx_counter (
                    sender_id INTEGER NOT NULL,
                    receiver_id INTEGER NOT NULL,
                    key_epoch INTEGER NOT NULL,
                    last_counter BLOB NOT NULL,
                    PRIMARY KEY (sender_id, receiver_id)
                )
            """)

    def _connect(self):
        db = sqlite3.connect(self.database_path, timeout=30, isolation_level=None)
        db.execute("PRAGMA busy_timeout=30000")
        return db

    def next_counter(self, sender_id: int, receiver_id: int, key_epoch: int) -> int:
        if not (_valid_node_id(sender_id) and _valid_node_id(receiver_id)):
            raise ValueError("sender_id and receiver_id must be non-reserved node IDs")
        if not 0 <= key_epoch <= MAX_EPOCH:
            raise ValueError("key_epoch must fit u32")
        with self._lock, closing(self._connect()) as db:
            try:
                db.execute("BEGIN IMMEDIATE")
                row = db.execute(
                    "SELECT key_epoch,last_counter FROM rp13e_tx_counter "
                    "WHERE sender_id=? AND receiver_id=?",
                    (sender_id, receiver_id),
                ).fetchone()
                if row is None:
                    counter = 1
                else:
                    stored_epoch = int(row[0])
                    stored_raw = row[1]
                    stored_counter = (
                        int.from_bytes(stored_raw, "big")
                        if isinstance(stored_raw, (bytes, bytearray))
                        else int(stored_raw)
                    )
                    if key_epoch < stored_epoch:
                        raise ValueError("cannot send with a retired key epoch")
                    if key_epoch > stored_epoch:
                        counter = 1
                    else:
                        if stored_counter >= MAX_COUNTER:
                            raise OverflowError("counter exhausted; rotate key epoch")
                        counter = stored_counter + 1
                db.execute("""
                    INSERT INTO rp13e_tx_counter(sender_id,receiver_id,key_epoch,last_counter)
                    VALUES(?,?,?,?)
                    ON CONFLICT(sender_id,receiver_id) DO UPDATE SET
                        key_epoch=excluded.key_epoch,
                        last_counter=excluded.last_counter
                """, (sender_id, receiver_id, key_epoch, counter.to_bytes(8, "big")))
                db.commit()
                return counter
            except Exception:
                db.rollback()
                raise


class SQLiteReplayStore:
    """Restart-safe, multi-process replay gate backed by SQLite transactions."""

    def __init__(self, database_path: str | Path):
        self.database_path = str(database_path)
        Path(self.database_path).parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        with closing(self._connect()) as db:
            db.execute("""
                CREATE TABLE IF NOT EXISTS rp13e_replay (
                    receiver_id INTEGER NOT NULL,
                    peer_id INTEGER NOT NULL,
                    key_epoch INTEGER NOT NULL,
                    last_counter BLOB NOT NULL,
                    PRIMARY KEY (receiver_id, peer_id)
                )
            """)

    def _connect(self):
        db = sqlite3.connect(self.database_path, timeout=30, isolation_level=None)
        db.execute("PRAGMA busy_timeout=30000")
        return db

    def accept(self, receiver_id: int, peer_id: int,
               key_epoch: int, counter: int) -> bool:
        if not (_valid_node_id(receiver_id) and _valid_node_id(peer_id)):
            return False
        if not 0 <= key_epoch <= MAX_EPOCH or not 1 <= counter <= MAX_COUNTER:
            return False
        with self._lock, closing(self._connect()) as db:
            try:
                db.execute("BEGIN IMMEDIATE")
                row = db.execute(
                    "SELECT key_epoch,last_counter FROM rp13e_replay "
                    "WHERE receiver_id=? AND peer_id=?",
                    (receiver_id, peer_id),
                ).fetchone()
                if row is not None:
                    stored_epoch = int(row[0])
                    stored_raw = row[1]
                    stored_counter = (
                        int.from_bytes(stored_raw, "big")
                        if isinstance(stored_raw, (bytes, bytearray))
                        else int(stored_raw)
                    )
                    if key_epoch < stored_epoch:
                        db.rollback()
                        return False
                    if key_epoch == stored_epoch and counter <= stored_counter:
                        db.rollback()
                        return False
                db.execute("""
                    INSERT INTO rp13e_replay(receiver_id,peer_id,key_epoch,last_counter)
                    VALUES(?,?,?,?)
                    ON CONFLICT(receiver_id,peer_id) DO UPDATE SET
                        key_epoch=excluded.key_epoch,
                        last_counter=excluded.last_counter
                """, (receiver_id, peer_id, key_epoch, counter.to_bytes(8, "big")))
                db.commit()
                return True
            except Exception:
                db.rollback()
                raise


def _nonce(key_epoch: int, counter: int) -> bytes:
    return key_epoch.to_bytes(4, "big") + counter.to_bytes(8, "big")


def _aad(magic: int, key_epoch: int, counter: int,
         sender_id: int, receiver_id: int) -> bytes:
    return (
        _AAD_DOMAIN + bytes((magic,))
        + key_epoch.to_bytes(4, "big")
        + counter.to_bytes(8, "big")
        + sender_id.to_bytes(2, "big")
        + receiver_id.to_bytes(2, "big")
    )


def seal_frame(inner_frame: bytes, session: ProtectedSession, counter: int,
               mnp_bridge: int | None = None) -> bytes:
    """Low-level encoder. Production senders should call seal_next_frame()."""
    if not session.active:
        raise ValueError("session is inactive")
    if not 1 <= counter <= MAX_COUNTER:
        raise ValueError("counter must be in 1..2^64-1; rotate keys before exhaustion")
    if not isinstance(inner_frame, (bytes, bytearray, memoryview)):
        raise TypeError("inner_frame must be bytes-like")
    raw = bytes(inner_frame)
    if codec.decode(raw, strict=False) is None:
        raise ValueError("inner_frame must be a valid 13-byte RP13 frame")
    if mnp_bridge is not None:
        if not isinstance(mnp_bridge, int) or not 0 <= mnp_bridge <= 0xFF:
            raise ValueError("mnp_bridge must be one byte")
        if codec.unpack_mnp_bridge(mnp_bridge)["mnp_verb"] not in _KNOWN_MNP_VERBS:
            raise ValueError("unknown or reserved MNP verb")
        plaintext = raw + bytes((mnp_bridge,))
    else:
        plaintext = raw
    magic = PROFILE_MAGIC
    epoch = session.key_epoch
    prefix = bytes((magic,)) + epoch.to_bytes(4, "big") + counter.to_bytes(8, "big")
    # On the sending endpoint local_id is the sender and peer_id is receiver.
    aad = _aad(magic, epoch, counter, session.local_id, session.peer_id)
    encrypted = ChaCha20Poly1305(session.key).encrypt(
        _nonce(epoch, counter), plaintext, aad
    )
    return prefix + encrypted


def seal_next_frame(inner_frame: bytes, session: ProtectedSession,
                    counter_store: SQLiteSendCounterStore,
                    mnp_bridge: int | None = None) -> bytes:
    """Production sender helper: allocate a durable nonce counter, then seal."""
    counter = counter_store.next_counter(
        session.local_id, session.peer_id, session.key_epoch
    )
    return seal_frame(inner_frame, session, counter, mnp_bridge=mnp_bridge)


class RP13EAdapter:
    """Decrypt, authenticate and replay-admit before returning RP13 semantics."""

    def __init__(self, replay_store: ReplayStore):
        self.replay_store = replay_store

    def verify_and_admit(self, envelope: bytes,
                         session: ProtectedSession) -> AuthenticatedFrame:
        if not isinstance(session, ProtectedSession) or not session.active:
            raise ValueError("trusted active protected session required")
        if not isinstance(envelope, (bytes, bytearray, memoryview)):
            raise ValueError("envelope must be bytes-like")
        raw = bytes(envelope)
        if len(raw) not in (MIN_WIRE_SIZE, MNP_WIRE_SIZE):
            raise ValueError("invalid protected envelope length")
        magic = raw[0]
        if magic != PROFILE_MAGIC:
            raise ValueError("unknown protected profile marker")
        epoch = int.from_bytes(raw[1:5], "big")
        counter = int.from_bytes(raw[5:13], "big")
        if epoch != session.key_epoch:
            raise ValueError("key epoch mismatch")
        if not 1 <= counter <= MAX_COUNTER:
            raise ValueError("invalid replay counter")
        aad = _aad(magic, epoch, counter, session.peer_id, session.local_id)
        plaintext = ChaCha20Poly1305(session.key).decrypt(
            _nonce(epoch, counter), raw[13:], aad
        )
        if len(plaintext) not in (codec.FRAME_SIZE, codec.MNP_FRAME_SIZE):
            raise ValueError("invalid authenticated payload length")
        if codec.decode(plaintext[:codec.FRAME_SIZE], strict=False) is None:
            raise ValueError("invalid authenticated RP13 inner frame")
        mnp = None
        if len(plaintext) == codec.MNP_FRAME_SIZE:
            decoded = codec.decode_mnp(plaintext, strict=False)
            if decoded is None:
                raise ValueError("invalid authenticated MNP bridge")
            if decoded["mnp_verb"] not in _KNOWN_MNP_VERBS:
                raise ValueError("unknown or reserved authenticated MNP verb")
            mnp = {
                "bridge": decoded["mnp_bridge"],
                "verb": decoded["mnp_verb"],
                "polarity": decoded["mnp_polarity"],
                "context": decoded["mnp_context"],
            }
        if not self.replay_store.accept(
            session.local_id, session.peer_id, epoch, counter
        ):
            raise ValueError("replayed or stale protected frame")
        return AuthenticatedFrame(
            peer_id=session.peer_id,
            local_id=session.local_id,
            key_epoch=epoch,
            counter=counter,
            inner_frame=plaintext[:codec.FRAME_SIZE],
            mnp=mnp,
        )
