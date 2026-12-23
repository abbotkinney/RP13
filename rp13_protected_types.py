"""Crypto-independent types shared by the RP13 engine and protected adapter."""
from __future__ import annotations

from dataclasses import dataclass, field

PROFILE_NAME = "rp13e"
KEY_SIZE = 32
MAX_EPOCH = (1 << 32) - 1


def _valid_node_id(value: int) -> bool:
    return isinstance(value, int) and 1 <= value <= 0xFFFE


@dataclass(frozen=True)
class ProtectedSession:
    """Trusted, locally provisioned directional peer session.

    The key must be unique to one sender->receiver direction. Construct this
    object only from the trusted identity/key-management layer, never from
    frame fields or caller-controlled network metadata.
    """
    peer_id: int
    local_id: int
    key: bytes = field(repr=False)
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
        if not isinstance(self.key_epoch, int) or not 0 <= self.key_epoch <= MAX_EPOCH:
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
