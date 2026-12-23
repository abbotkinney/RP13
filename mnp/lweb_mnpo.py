#!/usr/bin/env python3
"""lweb-mnpo: MNP overlay transport, wire version 3, multi-path peers.

Port of the "MNP Overlay v2.1" design from the user's Drive (Lweb/MNP/transport,
mnp_overlay_v2_1.py, 2026-12-20 21:36 PST), reviewed as untrusted third-party code and
rebuilt here. Spec, review findings and what was dropped: stateless/MNP-OVERLAY-V3.md.

What it carries: opaque 13- or 19-byte MNP/RP13 frames between configured peers over UDP.
It never parses them, never defines an RP13 opcode and never touches a radio band.

Wire (13-byte outer header, same layout as the Drive v2.0/v2.1 code):
    magic "MNPO" | ver=3 | type | bridge_id u16 | seq u32 | path_id u8
  1 HELLO      eph_x25519[32] nonce_i[16] ts_ms u64 | ed25519 sig[64]          (fixed 133 B)
  2 HELLO_ACK  eph_x25519[32] nonce_i[16] nonce_r[16] | ed25519 sig[64]        (fixed 141 B)
  3 FRAME      aead_nonce[12] ChaCha20-Poly1305(13|19 B frame, aad=header)     (54 or 60 B)
  4 KEEPALIVE  keyed-BLAKE2s tag[16] over header                               (fixed 29 B)
  5 PATH_PROBE kind u8 (0 req, 1 resp) t_ms u64 | keyed-BLAKE2s tag[16]        (fixed 38 B)
  6,7,8 (v2.1 INTRO / CANDIDATES / PUNCH_SYNC) are recognised and REJECTED.
Wire versions 1 and 2 (Drive v1 / v1.1) are REJECTED with reason old_wire_v1 / old_wire_v2,
never decoded; nothing is sent back to an old-wire sender.

Crypto: Ed25519 node identity (the node's existing $LWEB_STATE/node_ed25519.key) signs the
handshake; X25519 ephemeral ECDH; HKDF-SHA256 with a salt both sides compute identically
(the Drive code's order-dependent salt meant the two ends never derived the same key);
directional ChaCha20-Poly1305 and keyed-BLAKE2s keys; a 64-entry replay window per session
over the authenticated seq; HELLO freshness (timestamp + nonce cache).

Network rules: binds 127.0.0.1 or an explicitly allowlisted IPv4 address only (0.0.0.0,
'', '::' and hostnames are refused); peers are IPv4 literals; packets are accepted only from
a peer's allow_from networks (default: its endpoint IPs). No STUN, no relays, no port spray.
Off by default: the daemon (main) opens no socket unless a config is supplied.
"""
from __future__ import annotations

import hashlib
import hmac
import ipaddress
import json
import os
import pathlib
import socket
import struct
import sys
import threading
import time
from dataclasses import dataclass, field
from typing import Callable, Dict, List, Optional, Tuple

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey, Ed25519PublicKey
from cryptography.hazmat.primitives.asymmetric.x25519 import X25519PrivateKey, X25519PublicKey
from cryptography.hazmat.primitives.ciphers.aead import ChaCha20Poly1305
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

MAGIC = b"MNPO"
WIRE_VERSION = 3
HDR = struct.Struct(">4sBBHIB")
HDR_LEN = HDR.size  # 13

T_HELLO, T_HELLO_ACK, T_FRAME, T_KEEPALIVE, T_PROBE = 1, 2, 3, 4, 5
TYPE_NAMES = {1: "hello", 2: "hello_ack", 3: "frame", 4: "keepalive", 5: "probe"}
V21_UNSUPPORTED = {6: "intro", 7: "candidates", 8: "punch_sync"}

SIG = 64
TAG = 16
FRAME_SIZES = (13, 19)
BODY_LEN = {T_HELLO: 32 + 16 + 8 + SIG, T_HELLO_ACK: 32 + 16 + 16 + SIG,
            T_KEEPALIVE: TAG, T_PROBE: 1 + 8 + TAG}
FRAME_BODY_LENS = tuple(12 + n + 16 for n in FRAME_SIZES)
MAX_DGRAM = HDR_LEN + max(max(BODY_LEN.values()), max(FRAME_BODY_LENS))  # 141

CTX_HELLO = b"lweb-mnpo-v3/hello\x00"
CTX_ACK = b"lweb-mnpo-v3/ack\x00"
P_KA, P_PROBE = b"MNPO3ka\x00", b"MNPO3pr\x00"   # BLAKE2s personalisation (8 bytes)

REPLAY_WINDOW = 64
MAX_LEARNED_PATHS = 4


class WireError(ValueError):
    def __init__(self, reason: str):
        super().__init__(reason)
        self.reason = reason


class BindRefused(ValueError):
    pass


# ------------------------------------------------------------------ address policy
def check_bind(host: str, allow: Tuple[str, ...] = ()) -> str:
    """127.0.0.1, or an IPv4 literal the caller explicitly allowlisted. Never a wildcard."""
    if host in ("", "*", "::", "0", "0.0.0.0", "any"):
        raise BindRefused(f"wildcard bind refused: {host!r}")
    try:
        ip = ipaddress.IPv4Address(host)
    except ValueError:
        raise BindRefused(f"bind must be an IPv4 literal, got {host!r}") from None
    if ip.is_unspecified or ip.is_multicast or ip == ipaddress.IPv4Address("255.255.255.255"):
        raise BindRefused(f"bind refused: {host}")
    if str(ip) == "127.0.0.1" or str(ip) in allow:
        return str(ip)
    raise BindRefused(f"bind {host} is not 127.0.0.1 and not in the bind allowlist")


def parse_endpoint(ep: str) -> Tuple[str, int]:
    host, sep, port_s = str(ep).rpartition(":")
    if not sep or not port_s.isdigit():
        raise ValueError(f"bad endpoint {ep!r} (want ipv4:port)")
    ip = ipaddress.IPv4Address(host)  # hostnames refused: no DNS to arbitrary places
    port = int(port_s)
    if not 1 <= port <= 65535:
        raise ValueError(f"bad port in {ep!r}")
    if ip.is_unspecified or ip.is_multicast or ip == ipaddress.IPv4Address("255.255.255.255"):
        raise ValueError(f"endpoint address refused: {ep!r}")
    return str(ip), port


# ------------------------------------------------------------------ header codec
def encode_header(msg_type: int, bridge_id: int, seq: int, path_id: int = 0) -> bytes:
    if msg_type not in TYPE_NAMES:
        raise ValueError(f"type {msg_type} not sent by wire v3")
    if not 1 <= bridge_id <= 0xFFFF:
        raise ValueError("bridge_id out of range")
    return HDR.pack(MAGIC, WIRE_VERSION, msg_type, bridge_id, seq & 0xFFFFFFFF, path_id & 0xFF)


def decode_header(data: bytes) -> Tuple[int, int, int, int]:
    """-> (type, bridge_id, seq, path_id); raises WireError(reason) for anything not a
    well-formed, correctly sized wire-v3 datagram of a supported type."""
    if len(data) < 5:
        raise WireError("truncated")
    if data[:4] != MAGIC:
        raise WireError("bad_magic")
    ver = data[4]
    if ver in (1, 2):
        raise WireError(f"old_wire_v{ver}")
    if ver != WIRE_VERSION:
        raise WireError("bad_version")
    if len(data) < HDR_LEN:
        raise WireError("truncated")
    if len(data) > MAX_DGRAM:
        raise WireError("oversize")
    _m, _v, t, bid, seq, pid = HDR.unpack_from(data)
    if t in V21_UNSUPPORTED:
        raise WireError(f"unsupported_v21_{V21_UNSUPPORTED[t]}")
    if t not in TYPE_NAMES:
        raise WireError("bad_type")
    if bid == 0:
        raise WireError("bad_bridge_id")
    blen = len(data) - HDR_LEN
    want = FRAME_BODY_LENS if t == T_FRAME else (BODY_LEN[t],)
    if blen not in want:
        raise WireError("truncated" if blen < min(want) else "bad_length")
    return t, bid, seq, pid


def virtual_ip(bridge_id: int) -> str:
    if not 1 <= bridge_id <= 0xFFFF:
        raise ValueError("bridge_id out of range")
    return f"10.42.{bridge_id >> 8}.{bridge_id & 0xFF}"


# ------------------------------------------------------------------ crypto helpers
def raw_pub(sk: Ed25519PrivateKey) -> bytes:
    return sk.public_key().public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)


def x_pub(sk: X25519PrivateKey) -> bytes:
    return sk.public_key().public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)


def load_node_identity(state_dir) -> Ed25519PrivateKey:
    """The node's own Ed25519 identity (lweb_identity.py), PEM PKCS8, must be 0600."""
    p = pathlib.Path(state_dir) / "node_ed25519.key"
    if p.stat().st_mode & 0o077:
        raise RuntimeError("node identity key is not 0600")
    sk = serialization.load_pem_private_key(p.read_bytes(), password=None)
    if not isinstance(sk, Ed25519PrivateKey):
        raise RuntimeError("node identity key is not Ed25519")
    return sk


def mac16(key: bytes, person: bytes, msg: bytes) -> bytes:
    return hashlib.blake2s(msg, key=key, digest_size=TAG, person=person).digest()


@dataclass
class Session:
    aead_send: bytes
    aead_recv: bytes
    mac_send: bytes
    mac_recv: bytes
    sid: str
    initiator: bool
    nonce_i: bytes
    send_seq: int = 0
    win_top: int = 0
    win_bits: int = 0

    def next_seq(self) -> int:
        self.send_seq += 1
        if self.send_seq > 0xFFFFFFFF:
            raise RuntimeError("seq exhausted; rekey")
        return self.send_seq

    def replay_ok(self, seq: int) -> bool:
        if seq == 0:
            return False
        if seq > self.win_top:
            return True
        off = self.win_top - seq
        return off < REPLAY_WINDOW and not (self.win_bits >> off) & 1

    def replay_commit(self, seq: int) -> None:
        if seq > self.win_top:
            shift = seq - self.win_top
            self.win_bits = ((self.win_bits << shift) | 1) & ((1 << REPLAY_WINDOW) - 1)
            self.win_top = seq
        else:
            self.win_bits |= 1 << (self.win_top - seq)


def derive_session(my_id: int, peer_id: int, initiator: bool, shared: bytes,
                   eph_i: bytes, eph_r: bytes, nonce_i: bytes, nonce_r: bytes) -> Session:
    """Both ends feed identical inputs (ids sorted, initiator values first)."""
    lo, hi = sorted((my_id, peer_id))
    salt = hashlib.blake2s(eph_i + eph_r + nonce_i + nonce_r, person=b"MNPO3slt").digest()
    okm = HKDF(algorithm=hashes.SHA256(), length=128, salt=salt,
               info=b"lweb-mnpo-v3 session" + struct.pack(">HH", lo, hi)).derive(shared)
    k_i2r, k_r2i, m_i2r, m_r2i = okm[:32], okm[32:64], okm[64:96], okm[96:]
    sid = hashlib.blake2s(salt + bytes([lo & 0xFF]), digest_size=8).hexdigest()
    if initiator:
        return Session(k_i2r, k_r2i, m_i2r, m_r2i, sid, True, nonce_i)
    return Session(k_r2i, k_i2r, m_r2i, m_i2r, sid, False, nonce_i)


# ------------------------------------------------------------------ peers and paths
@dataclass
class Path:
    pid: int
    addr: Tuple[str, int]
    configured: bool = True
    last_rx: float = 0.0
    last_probe_tx: float = 0.0
    probe_outstanding: bool = False
    misses: int = 0
    rtt_ms: Optional[float] = None

    def up(self) -> bool:
        """Heard from, and our own probes on this path keep coming back (a one-way path
        that only delivers inbound goes down after 3 unanswered probes)."""
        return self.last_rx > 0 and self.misses < 3


@dataclass
class Peer:
    bridge_id: int
    pub: bytes
    paths: List[Path]
    allow_from: List[ipaddress.IPv4Network]
    session: Optional[Session] = None
    pending: Optional[Tuple[X25519PrivateKey, bytes, float]] = None  # eph, nonce_i, sent_at
    responded: Optional[Tuple[bytes, bytes, bytes]] = None           # nonce_i, eph_r_pub, nonce_r
    last_hello_tx: float = 0.0
    last_eph_i: Optional[bytes] = None                               # our eph of the live session

    def allowed(self, ip: str) -> bool:
        a = ipaddress.IPv4Address(ip)
        return any(a in n for n in self.allow_from)

    def path_by_addr(self, addr) -> Optional[Path]:
        return next((p for p in self.paths if p.addr == addr), None)

    def path_by_id(self, pid) -> Optional[Path]:
        return next((p for p in self.paths if p.pid == pid), None)

    def best_path(self) -> Optional[Path]:
        live = [p for p in self.paths if p.up()]
        if live:
            return min(live, key=lambda p: (p.rtt_ms if p.rtt_ms is not None else 1e9, p.misses, p.pid))
        heard = [p for p in self.paths if p.last_rx > 0]
        if heard:
            return max(heard, key=lambda p: p.last_rx)
        return self.paths[0] if self.paths else None


class Node:
    """Sans-IO core: handle(datagram, addr) and tick() emit datagrams through `sendto`."""

    def __init__(self, bridge_id: int, identity: Ed25519PrivateKey,
                 sendto: Callable[[bytes, Tuple[str, int]], None],
                 on_frame: Optional[Callable[[int, bytes, int], None]] = None,
                 clock: Callable[[], float] = time.monotonic, wall_ms: Callable[[], int] = None,
                 hello_interval: float = 1.0, probe_interval: float = 1.0, max_skew_ms: int = 120_000):
        if not 1 <= bridge_id <= 0xFFFF:
            raise ValueError("bridge_id out of range")
        self.bridge_id = bridge_id
        self.sk = identity
        self.pub = raw_pub(identity)
        self.sendto = sendto
        self.on_frame = on_frame
        self.clock = clock
        self.wall_ms = wall_ms or (lambda: int(time.time() * 1000))
        self.hello_interval = hello_interval
        self.probe_interval = probe_interval
        self.max_skew_ms = max_skew_ms
        self.peers: Dict[int, Peer] = {}
        self.stats: Dict[str, int] = {}
        self._hs_seq = 0  # seq for handshake packets (signed, not session-bound)
        self._seen_hello: Dict[Tuple[int, bytes], int] = {}
        self.lock = threading.RLock()

    # -- config
    def add_peer(self, bridge_id: int, pub_hex: str, endpoints: List[str],
                 allow_from: Optional[List[str]] = None) -> Peer:
        if bridge_id == self.bridge_id:
            raise ValueError("peer bridge_id equals our own")
        pub = bytes.fromhex(pub_hex)
        Ed25519PublicKey.from_public_bytes(pub)
        if not endpoints:
            raise ValueError("peer needs at least one endpoint")
        paths = [Path(i, parse_endpoint(e)) for i, e in enumerate(endpoints)]
        if len(paths) > 64:
            raise ValueError("too many endpoints")
        nets = [ipaddress.IPv4Network(n, strict=False) for n in (allow_from or [])] or \
               [ipaddress.IPv4Network(p.addr[0] + "/32") for p in paths]
        for n in nets:
            if n.prefixlen == 0:
                raise ValueError("allow_from 0.0.0.0/0 refused")
        peer = Peer(bridge_id, pub, paths, nets)
        self.peers[bridge_id] = peer
        return peer

    def _count(self, k: str):
        self.stats[k] = self.stats.get(k, 0) + 1

    def _hs_next(self) -> int:
        self._hs_seq = (self._hs_seq + 1) & 0xFFFFFFFF or 1
        return self._hs_seq

    # -- handshake out
    def connect(self, peer_id: int) -> None:
        """Send one HELLO (same ephemeral + nonce) on every path of the peer. Both ends may do
        this at once (simultaneous open): the lower bridge_id's HELLO wins."""
        with self.lock:
            peer = self.peers[peer_id]
            now = self.clock()
            if peer.pending is None or now - peer.pending[2] > 10.0:
                peer.pending = (X25519PrivateKey.generate(), os.urandom(16), now)
            eph, nonce_i, _ = peer.pending
            body = x_pub(eph) + nonce_i + struct.pack(">Q", self.wall_ms())
            peer.last_hello_tx = now
            for p in peer.paths:
                hdr = encode_header(T_HELLO, self.bridge_id, self._hs_next(), p.pid)
                sig = self.sk.sign(CTX_HELLO + hdr + body)
                self.sendto(hdr + body + sig, p.addr)
            self._count("tx_hello")

    # -- data out
    def send_frame(self, peer_id: int, frame: bytes, path_id: Optional[int] = None) -> int:
        if len(frame) not in FRAME_SIZES:
            raise ValueError("MNP frame must be 13 or 19 bytes")
        with self.lock:
            peer = self.peers[peer_id]
            if peer.session is None:
                raise RuntimeError("no session with peer")
            path = peer.path_by_id(path_id) if path_id is not None else peer.best_path()
            if path is None:
                raise RuntimeError("no path")
            hdr = encode_header(T_FRAME, self.bridge_id, peer.session.next_seq(), path.pid)
            n = os.urandom(12)
            ct = ChaCha20Poly1305(peer.session.aead_send).encrypt(n, bytes(frame), hdr)
            self.sendto(hdr + n + ct, path.addr)
            self._count("tx_frame")
            return path.pid

    def send_keepalive(self, peer_id: int) -> None:
        with self.lock:
            peer = self.peers[peer_id]
            if not peer.session:
                return
            path = peer.best_path()
            hdr = encode_header(T_KEEPALIVE, self.bridge_id, peer.session.next_seq(), path.pid)
            self.sendto(hdr + mac16(peer.session.mac_send, P_KA, hdr), path.addr)

    def _send_probe(self, peer: Peer, path: Path, kind: int, t_ms: int, to=None, pid=None):
        hdr = encode_header(T_PROBE, self.bridge_id, peer.session.next_seq(),
                            path.pid if pid is None else pid)
        body = struct.pack(">BQ", kind, t_ms)
        self.sendto(hdr + body + mac16(peer.session.mac_send, P_PROBE, hdr + body), to or path.addr)

    # -- timers
    def tick(self) -> None:
        with self.lock:
            now = self.clock()
            for peer in self.peers.values():
                if peer.session is None:
                    if now - peer.last_hello_tx >= self.hello_interval:
                        self.connect(peer.bridge_id)
                    continue
                for p in peer.paths:
                    if now - p.last_probe_tx < self.probe_interval:
                        continue
                    if p.probe_outstanding:
                        p.misses += 1
                    p.probe_outstanding = True
                    p.last_probe_tx = now
                    self._send_probe(peer, p, 0, int(now * 1000) & 0xFFFFFFFFFFFFFFFF)

    # -- input
    def handle(self, data: bytes, addr: Tuple[str, int]) -> Optional[str]:
        """Returns None if accepted, else the drop reason (also counted in self.stats)."""
        with self.lock:
            try:
                reason = self._handle(data, addr)
            except WireError as e:
                reason = e.reason
            except Exception as e:  # never let a datagram kill the loop
                reason = "internal_" + type(e).__name__
            self._count("drop_" + reason if reason else "rx_ok")
            return reason

    def _handle(self, data: bytes, addr) -> Optional[str]:
        t, bid, seq, pid = decode_header(data)
        peer = self.peers.get(bid)
        if peer is None:
            return "unknown_peer"
        if not peer.allowed(addr[0]):
            return "addr_not_allowed"
        hdr, body = data[:HDR_LEN], data[HDR_LEN:]
        if t == T_HELLO:
            return self._on_hello(peer, hdr, body, pid, addr)
        if t == T_HELLO_ACK:
            return self._on_ack(peer, hdr, body, pid, addr)
        s = peer.session
        if s is None:
            return "no_session"
        if not s.replay_ok(seq):
            return "replay"
        if t == T_FRAME:
            try:
                frame = ChaCha20Poly1305(s.aead_recv).decrypt(body[:12], body[12:], hdr)
            except Exception:
                return "bad_tag"
            if len(frame) not in FRAME_SIZES:
                return "bad_frame_len"
            s.replay_commit(seq)
            self._rx_path(peer, addr)
            if self.on_frame:
                self.on_frame(bid, frame, pid)
            return None
        if t == T_KEEPALIVE:
            if not hmac.compare_digest(body, mac16(s.mac_recv, P_KA, hdr)):
                return "bad_tag"
            s.replay_commit(seq)
            self._rx_path(peer, addr)
            return None
        if t == T_PROBE:
            if not hmac.compare_digest(body[9:], mac16(s.mac_recv, P_PROBE, hdr + body[:9])):
                return "bad_tag"
            kind, t_ms = struct.unpack(">BQ", body[:9])
            if kind not in (0, 1):
                return "bad_probe_kind"
            s.replay_commit(seq)
            if kind == 0:
                rx = self._rx_path(peer, addr)
                # answer on the same underlay address, echoing the sender's path id
                self._send_probe(peer, rx, 1, t_ms, to=addr, pid=pid)
                return None
            p = peer.path_by_id(pid)
            if p is None or p.addr != addr:
                # a reply only proves the path it came back on; never let one path's
                # answer keep another path alive (or rewrite its address)
                return "probe_path_mismatch"
            p.last_rx = self.clock()
            p.misses = 0
            p.probe_outstanding = False
            p.rtt_ms = max(0.0, self.clock() * 1000 - t_ms)
            return None
        return "bad_type"

    def _rx_path(self, peer: Peer, addr) -> Path:
        p = peer.path_by_addr(addr)
        if p is None:
            learned = [q for q in peer.paths if not q.configured]
            same_ip = next((q for q in learned if q.addr[0] == addr[0]), None)
            if same_ip is not None:
                same_ip.addr = addr
                p = same_ip
            elif len(learned) < MAX_LEARNED_PATHS:
                p = Path(128 + len(learned), addr, configured=False)
                peer.paths.append(p)
                self._count("path_learned")
            else:
                p = learned[-1]
                p.addr = addr
        p.last_rx = self.clock()  # inbound only; `misses` is reset only by a round trip
        return p

    def _on_hello(self, peer: Peer, hdr, body, pid, addr) -> Optional[str]:
        eph_i, nonce_i, ts = body[:32], body[32:48], struct.unpack(">Q", body[48:56])[0]
        try:
            Ed25519PublicKey.from_public_bytes(peer.pub).verify(body[56:], CTX_HELLO + hdr + body[:56])
        except InvalidSignature:
            return "bad_signature"
        if abs(self.wall_ms() - ts) > self.max_skew_ms:
            return "stale_hello"
        # Same HELLO arriving on another path (or retransmitted): answer identically.
        if peer.responded and peer.responded[0] == nonce_i:
            _n, eph_r_pub, nonce_r = peer.responded
            self._send_ack(peer, eph_r_pub, nonce_i, nonce_r, eph_i, pid, addr)
            self._rx_path(peer, addr)
            return None
        key = (peer.bridge_id, nonce_i)
        self._gc_seen()
        if key in self._seen_hello:
            return "replay_hello"
        if peer.pending is not None and self.bridge_id < peer.bridge_id:
            return "hello_collision_ignored"  # our HELLO wins; they will answer it
        self._seen_hello[key] = self.wall_ms()
        peer.pending = None
        eph_r = X25519PrivateKey.generate()
        nonce_r = os.urandom(16)
        try:
            shared = eph_r.exchange(X25519PublicKey.from_public_bytes(eph_i))
        except ValueError:
            return "bad_point"
        eph_r_pub = x_pub(eph_r)
        peer.session = derive_session(self.bridge_id, peer.bridge_id, False, shared,
                                      eph_i, eph_r_pub, nonce_i, nonce_r)
        peer.responded = (nonce_i, eph_r_pub, nonce_r)
        self._rx_path(peer, addr)
        self._send_ack(peer, eph_r_pub, nonce_i, nonce_r, eph_i, pid, addr)
        self._count("session_responder")
        return None

    def _send_ack(self, peer, eph_r_pub, nonce_i, nonce_r, eph_i, pid, addr):
        abody = eph_r_pub + nonce_i + nonce_r
        ahdr = encode_header(T_HELLO_ACK, self.bridge_id, self._hs_next(), pid)
        self.sendto(ahdr + abody + self.sk.sign(CTX_ACK + ahdr + abody + eph_i), addr)

    def _on_ack(self, peer: Peer, hdr, body, pid, addr) -> Optional[str]:
        eph_r, nonce_i, nonce_r = body[:32], body[32:48], body[48:64]
        if peer.pending is None:
            # duplicate ACK for the session we already completed via another path
            if peer.session and peer.session.initiator and peer.session.nonce_i == nonce_i:
                return self._ack_dup(peer, hdr, body, pid, addr)
            return "unsolicited_ack"
        eph, my_nonce, _ = peer.pending
        if nonce_i != my_nonce:
            return "ack_nonce_mismatch"
        eph_i = x_pub(eph)
        try:
            Ed25519PublicKey.from_public_bytes(peer.pub).verify(body[64:], CTX_ACK + hdr + body[:64] + eph_i)
        except InvalidSignature:
            return "bad_signature"
        try:
            shared = eph.exchange(X25519PublicKey.from_public_bytes(eph_r))
        except ValueError:
            return "bad_point"
        peer.session = derive_session(self.bridge_id, peer.bridge_id, True, shared,
                                      eph_i, eph_r, nonce_i, nonce_r)
        peer.last_eph_i = eph_i
        peer.pending = None
        self._touch_own_path(peer, pid, addr)
        self._count("session_initiator")
        return None

    def _ack_dup(self, peer, hdr, body, pid, addr):
        eph_i = peer.last_eph_i
        if eph_i is None:
            return "unsolicited_ack"
        try:
            Ed25519PublicKey.from_public_bytes(peer.pub).verify(body[64:], CTX_ACK + hdr + body[:64] + eph_i)
        except InvalidSignature:
            return "bad_signature"
        self._touch_own_path(peer, pid, addr)
        return None

    def _touch_own_path(self, peer: Peer, pid: int, addr) -> Path:
        """A reply that echoes one of OUR path ids and comes back from that path's address
        marks it alive; from any other (allowlisted) address it is a learned path."""
        p = peer.path_by_id(pid)
        if p is not None and p.addr == addr:
            p.last_rx, p.misses = self.clock(), 0
            return p
        return self._rx_path(peer, addr)

    def _gc_seen(self):
        if len(self._seen_hello) > 4096:
            cut = self.wall_ms() - 2 * self.max_skew_ms
            self._seen_hello = {k: v for k, v in self._seen_hello.items() if v >= cut}
            while len(self._seen_hello) > 4096:
                self._seen_hello.pop(next(iter(self._seen_hello)))


# ------------------------------------------------------------------ UDP runner
class UdpNode:
    """A Node on one UDP socket bound to 127.0.0.1 or an allowlisted address."""

    def __init__(self, bridge_id: int, identity: Ed25519PrivateKey, bind: str = "127.0.0.1",
                 port: int = 0, bind_allow: Tuple[str, ...] = (), **kw):
        host = check_bind(bind, tuple(bind_allow))
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        try:
            self.sock.bind((host, port))
        except OSError:
            self.sock.close()
            raise
        self.addr = self.sock.getsockname()
        self.node = Node(bridge_id, identity, self._sendto, **kw)
        self._run = False
        self._t: Optional[threading.Thread] = None

    def _sendto(self, data, addr):
        try:
            self.sock.sendto(data, addr)
        except OSError:
            self.node._count("tx_error")

    def start(self):
        self._run = True
        self.sock.settimeout(0.05)

        def loop():
            while self._run:
                try:
                    data, addr = self.sock.recvfrom(2048)
                    self.node.handle(data, addr)
                except socket.timeout:
                    pass
                except OSError:
                    if not self._run:
                        break
                    continue
                self.node.tick()
        self._t = threading.Thread(target=loop, daemon=True)
        self._t.start()
        return self

    def stop(self):
        self._run = False
        if self._t:
            self._t.join(1)
        self.sock.close()


# ------------------------------------------------------------------ daemon (off by default)
def main() -> int:
    from lweb_common import STATE, console, write_status
    p = os.environ.get("LWEB_MNPO_CONFIG") or "/sys/firmware/qemu_fw_cfg/by_name/opt/lweb/mnpo/raw"
    try:
        cfg = json.loads(pathlib.Path(p).read_text())
    except (OSError, ValueError):
        cfg = None
    if not cfg:
        write_status("mnpo", {"state": "off"})
        console("MNPO off (no config; no socket opened)")
        return 0
    sk = load_node_identity(STATE)
    u = UdpNode(int(cfg["bridge_id"]), sk, cfg.get("bind", "127.0.0.1"), int(cfg.get("port", 4413)),
                tuple(cfg.get("bind_allow", ())),
                on_frame=lambda b, f, pid: console(f"MNPO frame from={b} path={pid} len={len(f)} "
                                                  f"h={hashlib.blake2s(f, digest_size=4).hexdigest()}"))
    for pc in cfg.get("peers", []):
        u.node.add_peer(int(pc["bridge_id"]), pc["pub"], pc["endpoints"], pc.get("allow_from"))
    console(f"MNPO up wire=v{WIRE_VERSION} bind={u.addr[0]}:{u.addr[1]} peers={len(u.node.peers)}")
    write_status("mnpo", {"state": "up", "bind": f"{u.addr[0]}:{u.addr[1]}", "peers": sorted(u.node.peers)})
    u.start()
    while True:
        time.sleep(30)
        write_status("mnpo", {"state": "up", "bind": f"{u.addr[0]}:{u.addr[1]}", "stats": u.node.stats})


if __name__ == "__main__":
    sys.exit(main())
