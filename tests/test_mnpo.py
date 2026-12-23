#!/usr/bin/env python3
"""Host tests for the MNP overlay transport, wire v3 (node/lweb_mnpo.py,
stateless/MNP-OVERLAY-V3.md). Run: python3 -m unittest discover -s tests -v
Everything binds 127.0.0.1; nothing leaves the host."""
import os
import random
import socket
import stat
import struct
import sys
import tempfile
import threading
import time
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path[:0] = [os.path.join(ROOT, "mnp")]

import lweb_mnpo as M  # noqa: E402
from cryptography.hazmat.primitives import serialization  # noqa: E402
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey  # noqa: E402

F13 = bytes(range(13))
F19 = bytes(range(100, 119))


def key():
    return Ed25519PrivateKey.generate()


def hexpub(sk):
    return M.raw_pub(sk).hex()


class Net:
    """In-memory datagram fabric for the sans-IO core. addr -> node; per-link drop switch."""

    def __init__(self):
        self.nodes, self.q, self.down, self.log = {}, [], set(), []
        self.t = 1000.0

    def clock(self):
        return self.t

    def add(self, bid, sk, port, **kw):
        addr = ("127.0.0.1", port)
        n = M.Node(bid, sk, lambda d, to, a=addr: self.q.append((a, to, d)), clock=self.clock, **kw)
        n.addr = addr
        self.nodes[addr] = n
        return n

    def run(self, steps=50, tick=True):
        for _ in range(steps):
            if tick:
                for n in list(self.nodes.values()):
                    n.tick()
            q, self.q = self.q, []
            for src, dst, d in q:
                self.log.append((src, dst, d))
                if (src, dst) in self.down or dst not in self.nodes:
                    continue
                self.nodes[dst].handle(d, src)
            self.t += 0.25


def pair(net=None, a_eps=None, b_eps=None):
    net = net or Net()
    ka, kb = key(), key()
    A = net.add(10, ka, 4001)
    B = net.add(11, kb, 4002)
    A.add_peer(11, hexpub(kb), a_eps or ["127.0.0.1:4002"])
    B.add_peer(10, hexpub(ka), b_eps or ["127.0.0.1:4001"])
    return net, A, B, ka, kb


class Header(unittest.TestCase):
    def test_round_trip_all_types(self):
        for t in M.TYPE_NAMES:
            body = bytes(M.FRAME_BODY_LENS[0] if t == M.T_FRAME else M.BODY_LEN[t])
            h = M.encode_header(t, 513, 0xDEADBEEF, 7)
            self.assertEqual(len(h), 13)
            self.assertEqual(M.decode_header(h + body), (t, 513, 0xDEADBEEF, 7))

    def test_old_wire_rejected_with_reason(self):
        v2 = struct.pack(">4sBBHIB", b"MNPO", 2, 1, 10, 1, 0) + bytes(112)    # Drive v1.1 = wire 2
        v1 = struct.pack(">4sBBHI", b"MNPO", 1, 1, 10, 1) + bytes(80)
        for d, r in ((v1, "old_wire_v1"), (v2, "old_wire_v2"),
                     (b"MNPO\x04" + bytes(40), "bad_version"), (b"XXXX\x03" + bytes(40), "bad_magic")):
            with self.assertRaises(M.WireError) as cm:
                M.decode_header(d)
            self.assertEqual(cm.exception.reason, r)

    def test_v21_extension_types_rejected(self):
        for t, name in M.V21_UNSUPPORTED.items():
            d = struct.pack(">4sBBHIB", b"MNPO", 3, t, 10, 1, 0) + bytes(20)
            with self.assertRaises(M.WireError) as cm:
                M.decode_header(d)
            self.assertEqual(cm.exception.reason, "unsupported_v21_" + name)

    def test_drive_v21_shaped_hello_rejected(self):
        # Drive v2.0/v2.1 HELLO: same 13-byte header, ver 3, but body eph32+nonce16+sig64 (no ts)
        d = M.HDR.pack(b"MNPO", 3, 1, 10, 1, 0) + bytes(48 + 64)
        with self.assertRaises(M.WireError) as cm:
            M.decode_header(d)
        self.assertEqual(cm.exception.reason, "truncated")

    def test_every_truncation_and_extension(self):
        for t in M.TYPE_NAMES:
            body = bytes(M.FRAME_BODY_LENS[0] if t == M.T_FRAME else M.BODY_LEN[t])
            full = M.encode_header(t, 9, 1) + body
            for n in range(len(full)):
                with self.assertRaises(M.WireError):
                    M.decode_header(full[:n])
            with self.assertRaises(M.WireError):
                M.decode_header(full + b"\x00")


class Policy(unittest.TestCase):
    def test_bind_policy(self):
        for h in ("0.0.0.0", "", "::", "*", "localhost", "10.0.0.5", "224.0.0.1", "255.255.255.255"):
            with self.assertRaises(M.BindRefused, msg=h):
                M.check_bind(h)
        self.assertEqual(M.check_bind("127.0.0.1"), "127.0.0.1")
        with self.assertRaises(M.BindRefused):
            M.check_bind("127.0.0.2")
        self.assertEqual(M.check_bind("127.0.0.2", ("127.0.0.2",)), "127.0.0.2")
        with self.assertRaises(M.BindRefused):
            M.UdpNode(1, key(), "0.0.0.0", 0)

    def test_endpoint_and_allow_policy(self):
        n = M.Node(1, key(), lambda d, a: None)
        for ep in ("example.com:4413", "0.0.0.0:1", "127.0.0.1", "127.0.0.1:0", "1.2.3.4:70000", "224.1.1.1:5"):
            with self.assertRaises(ValueError, msg=ep):
                n.add_peer(2, hexpub(key()), [ep])
        with self.assertRaises(ValueError):
            n.add_peer(2, hexpub(key()), ["127.0.0.1:5"], allow_from=["0.0.0.0/0"])
        with self.assertRaises(ValueError):
            n.add_peer(1, hexpub(key()), ["127.0.0.1:5"])

    def test_node_identity_key_file(self):
        with tempfile.TemporaryDirectory() as d:
            sk = key()
            p = os.path.join(d, "node_ed25519.key")
            fd = os.open(p, os.O_WRONLY | os.O_CREAT, 0o600)
            os.write(fd, sk.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                          serialization.NoEncryption()))
            os.close(fd)
            self.assertEqual(M.raw_pub(M.load_node_identity(d)), M.raw_pub(sk))
            os.chmod(p, 0o644)
            with self.assertRaises(RuntimeError):
                M.load_node_identity(d)


class Core(unittest.TestCase):
    def test_handshake_same_keys_and_frames_both_ways(self):
        net, A, B, *_ = pair()
        got = []
        A.on_frame = lambda b, f, p: got.append(("A", b, f))
        B.on_frame = lambda b, f, p: got.append(("B", b, f))
        A.connect(11)
        net.run(3, tick=False)
        sa, sb = A.peers[11].session, B.peers[10].session
        self.assertIsNotNone(sa)
        self.assertIsNotNone(sb)
        self.assertEqual(sa.sid, sb.sid)
        self.assertEqual(sa.aead_send, sb.aead_recv)
        self.assertEqual(sa.aead_recv, sb.aead_send)
        self.assertNotEqual(sa.aead_send, sa.aead_recv)  # directional keys
        A.send_frame(11, F19)
        B.send_frame(10, F13)
        net.run(2, tick=False)
        self.assertIn(("B", 10, F19), got)
        self.assertIn(("A", 11, F13), got)
        with self.assertRaises(ValueError):
            A.send_frame(11, bytes(14))

    def test_frame_on_wire_is_encrypted_and_sized(self):
        net, A, B, *_ = pair()
        A.connect(11)
        net.run(3, tick=False)
        A.send_frame(11, F19)
        net.run(1, tick=False)
        d = net.log[-1][2]
        self.assertEqual(len(d), 13 + 12 + 19 + 16)
        self.assertNotIn(F19, d)

    def test_simultaneous_open_converges(self):
        net, A, B, *_ = pair()
        A.connect(11)
        B.connect(10)
        net.run(4, tick=False)
        self.assertEqual(A.peers[11].session.sid, B.peers[10].session.sid)
        self.assertTrue(A.peers[11].session.initiator)  # lower bridge_id's HELLO wins
        self.assertGreaterEqual(A.stats.get("drop_hello_collision_ignored", 0), 1)

    def test_tick_auto_connects(self):
        net, A, B, *_ = pair()
        net.run(4)
        self.assertEqual(A.peers[11].session.sid, B.peers[10].session.sid)

    def test_replay_and_window(self):
        net, A, B, *_ = pair()
        got = []
        B.on_frame = lambda b, f, p: got.append(f)
        A.connect(11)
        net.run(3, tick=False)
        pkts = []
        A.sendto = lambda d, a: pkts.append(d)
        for i in range(70):
            A.send_frame(11, bytes([i]) * 13)
        src = ("127.0.0.1", 4001)
        self.assertIsNone(B.handle(pkts[5], src))
        self.assertEqual(B.handle(pkts[5], src), "replay")
        self.assertIsNone(B.handle(pkts[3], src))        # out of order, inside window
        self.assertIsNone(B.handle(pkts[69], src))
        self.assertEqual(B.handle(pkts[4], src), "replay")  # 65 behind top: outside window
        self.assertIsNone(B.handle(pkts[60], src))
        self.assertEqual(len(got), 4)

    def test_replayed_hello_does_not_reset_session(self):
        net, A, B, *_ = pair()
        A.connect(11)
        net.run(3, tick=False)
        hello = next(d for s, t, d in net.log if d[5] == M.T_HELLO)
        sid = B.peers[10].session.sid
        A.connect(11)  # new handshake -> B now remembers a new nonce
        net.run(3, tick=False)
        sid2 = B.peers[10].session.sid
        self.assertNotEqual(sid, sid2)
        self.assertEqual(B.handle(hello, ("127.0.0.1", 4001)), "replay_hello")
        self.assertEqual(B.peers[10].session.sid, sid2)

    def test_stale_hello_rejected(self):
        net, A, B, *_ = pair()
        A.wall_ms = lambda: int(time.time() * 1000) - 10 * 60 * 1000
        A.connect(11)
        net.run(2, tick=False)
        self.assertIsNone(B.peers[10].session)
        self.assertEqual(B.stats.get("drop_stale_hello"), 1)

    def test_wrong_identity_rejected(self):
        net = Net()
        ka, kb, impostor = key(), key(), key()
        A = net.add(10, ka, 4001)
        B = net.add(11, impostor, 4002)
        A.add_peer(11, hexpub(kb), ["127.0.0.1:4002"])
        B.add_peer(10, hexpub(ka), ["127.0.0.1:4001"])
        net.run(6)
        self.assertIsNone(A.peers[11].session)
        self.assertGreaterEqual(A.stats.get("drop_bad_signature", 0), 1)

    def test_unknown_peer_and_disallowed_addr(self):
        net, A, B, *_ = pair()
        A.connect(11)
        net.run(1, tick=False)
        hello = net.log[-1][2]
        self.assertEqual(B.handle(hello, ("127.0.0.9", 4001)), "addr_not_allowed")
        C = M.Node(12, key(), lambda d, a: None)
        self.assertEqual(C.handle(hello, ("127.0.0.1", 4001)), "unknown_peer")

    def test_no_reply_to_old_wire_or_garbage(self):
        net, A, B, *_ = pair()
        sent = []
        B.sendto = lambda d, a: sent.append(d)
        B.handle(struct.pack(">4sBBHI", b"MNPO", 2, 1, 10, 1) + bytes(112), ("127.0.0.1", 4001))
        B.handle(b"MNPO\x01" + bytes(100), ("127.0.0.1", 4001))
        self.assertEqual(sent, [])
        self.assertEqual(B.stats.get("drop_old_wire_v2"), 1)
        self.assertEqual(B.stats.get("drop_old_wire_v1"), 1)

    def test_fuzz_bitflips_truncations_random(self):
        net, A, B, *_ = pair()
        got = []
        B.on_frame = lambda b, f, p: got.append(f)
        A.connect(11)
        net.run(3, tick=False)
        valid = []
        A.sendto = lambda d, a: valid.append(d)
        A.send_frame(11, F19)
        A.send_keepalive(11)
        A._send_probe(A.peers[11], A.peers[11].paths[0], 0, 5)
        A.peers[11].pending = None
        A.connect(11)
        rnd = random.Random(1234)
        src = ("127.0.0.1", 4001)
        n = 0
        for v in valid:
            for i in range(len(v)):               # every single-byte corruption
                for bit in (0x01, 0x80):
                    d = bytearray(v)
                    d[i] ^= bit
                    r = B.handle(bytes(d), src)
                    n += 1
                    self.assertFalse(r is not None and r.startswith("internal"), (i, r))
            for k in range(len(v)):               # every truncation
                r = B.handle(v[:k], src)
                n += 1
                self.assertIsNotNone(r)
        for _ in range(20000):                    # random datagrams, header-shaped and not
            if rnd.random() < 0.5:
                d = M.HDR.pack(b"MNPO", rnd.choice((1, 2, 3, 3, 3, 4)), rnd.randint(0, 9), rnd.choice((10, 11, 99)),
                               rnd.getrandbits(32), rnd.randint(0, 255)) + rnd.randbytes(rnd.randint(0, 160))
            else:
                d = rnd.randbytes(rnd.randint(0, 300))
            r = B.handle(d, src)
            n += 1
            self.assertFalse(r is not None and r.startswith("internal"), r)
        self.assertEqual(got, [])                 # no forged frame ever delivered
        self.assertGreater(n, 20000)
        self.assertFalse([k for k in B.stats if k.startswith("drop_internal")], B.stats)

    def test_multipath_dead_first_endpoint_fails_over(self):
        net = Net()
        ka, kb = key(), key()
        A = net.add(10, ka, 4001)
        B = net.add(11, kb, 4002)
        A.add_peer(11, hexpub(kb), ["127.0.0.1:4999", "127.0.0.1:4002"])  # path 0 is dead
        B.add_peer(10, hexpub(ka), ["127.0.0.1:4001"])
        got = []
        B.on_frame = lambda b, f, p: got.append(f)
        net.run(10)
        self.assertIsNotNone(A.peers[11].session)
        self.assertEqual(A.peers[11].best_path().pid, 1)
        self.assertFalse(A.peers[11].paths[0].up())
        A.send_frame(11, F13)
        net.run(1, tick=False)
        self.assertEqual(got, [F13])

    def test_multipath_live_path_dies_mid_session(self):
        net = Net()
        ka, kb = key(), key()
        A = net.add(10, ka, 4001)
        B = net.add(11, kb, 4002)
        # B also reachable as 127.0.0.1:4003 (a second underlay address forwarding to B)
        A.add_peer(11, hexpub(kb), ["127.0.0.1:4003", "127.0.0.1:4002"])
        B.add_peer(10, hexpub(ka), ["127.0.0.1:4001"])
        fwd_addr, a_addr, b_addr = ("127.0.0.1", 4003), A.addr, B.addr

        class Fwd:  # second underlay address for B: forwards both ways, re-sourcing like a NAT/relay
            def handle(self, d, a):
                net.q.append((fwd_addr, b_addr if a == a_addr else a_addr, d))

            def tick(self):
                pass
        net.nodes[fwd_addr] = Fwd()
        got = []
        B.on_frame = lambda b, f, p: got.append(p)
        net.run(10)
        peer = A.peers[11]
        self.assertTrue(peer.paths[0].up() and peer.paths[1].up())
        A.send_frame(11, F13, path_id=0)
        net.run(1, tick=False)
        net.down.add((("127.0.0.1", 4001), ("127.0.0.1", 4003)))   # path 0 dies (outbound)
        net.run(20)  # 5 s of 1 s probes; down after 3 unanswered
        self.assertFalse(peer.paths[0].up())
        self.assertEqual(peer.best_path().pid, 1)
        A.send_frame(11, F19)
        net.run(1, tick=False)
        self.assertEqual(got, [0, 1])
        net.down.clear()                                           # path 0 comes back
        net.run(8)
        self.assertTrue(peer.paths[0].up())


def free_port():
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    s.bind(("127.0.0.1", 0))
    p = s.getsockname()[1]
    s.close()
    return p


class Relay:
    """127.0.0.1 UDP forwarder standing in for a second underlay path (e.g. another NIC/NAT)."""

    def __init__(self, target):
        self.front = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.front.bind(("127.0.0.1", 0))
        self.back = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.back.bind(("127.0.0.1", 0))
        self.port, self.target, self.client, self.on = self.front.getsockname()[1], target, None, True
        for s in (self.front, self.back):
            s.settimeout(0.05)
        threading.Thread(target=self._fwd, daemon=True).start()

    def _fwd(self):
        while self.on:
            for s in (self.front, self.back):
                try:
                    d, a = s.recvfrom(2048)
                except (socket.timeout, OSError):
                    continue
                if s is self.front:
                    self.client = a
                    self.back.sendto(d, self.target)
                elif self.client:
                    self.front.sendto(d, self.client)

    def close(self):
        self.on = False
        time.sleep(0.1)
        self.front.close()
        self.back.close()


def wait(cond, t=5.0):
    end = time.time() + t
    while time.time() < end:
        if cond():
            return True
        time.sleep(0.02)
    return bool(cond())


class Udp(unittest.TestCase):
    """Real sockets on 127.0.0.1: three peers, full mesh, then a path failure."""

    def setUp(self):
        self.keys = {b: key() for b in (10, 11, 12)}
        self.nodes = {b: M.UdpNode(b, self.keys[b], "127.0.0.1", 0, hello_interval=0.2, probe_interval=0.2)
                      for b in self.keys}
        self.got = []
        for b, u in self.nodes.items():
            u.node.on_frame = lambda src, f, p, me=b: self.got.append((src, me, f))

    def tearDown(self):
        for u in self.nodes.values():
            u.stop()

    def test_three_peers_full_mesh(self):
        for b, u in self.nodes.items():
            self.assertEqual(u.addr[0], "127.0.0.1")
            for o, v in self.nodes.items():
                if o != b:
                    u.node.add_peer(o, hexpub(self.keys[o]), [f"127.0.0.1:{v.addr[1]}"])
        for u in self.nodes.values():
            u.start()
        ok = wait(lambda: all(p.session for u in self.nodes.values() for p in u.node.peers.values()))
        self.assertTrue(ok, {b: u.node.stats for b, u in self.nodes.items()})
        for b, u in self.nodes.items():
            for o in u.node.peers:
                self.assertEqual(u.node.peers[o].session.sid, self.nodes[o].node.peers[b].session.sid)
        sent = set()
        for b, u in self.nodes.items():
            for o in u.node.peers:
                f = bytes([b, o]) * 6 + b"\x00" if (b + o) % 2 else bytes([b, o]) * 9 + b"\x00"
                u.node.send_frame(o, f)
                sent.add((b, o, f))
        self.assertTrue(wait(lambda: set(self.got) >= sent), (sent, self.got))
        self.assertEqual(len(self.got), 6)

    def test_udp_failover_through_relay(self):
        A, B = self.nodes[10], self.nodes[11]
        relay = Relay(("127.0.0.1", B.addr[1]))
        A.node.add_peer(11, hexpub(self.keys[11]), [f"127.0.0.1:{relay.port}", f"127.0.0.1:{B.addr[1]}"])
        B.node.add_peer(10, hexpub(self.keys[10]), [f"127.0.0.1:{A.addr[1]}"])
        A.start()
        B.start()
        peer = A.node.peers[11]
        self.assertTrue(wait(lambda: peer.session and all(p.up() for p in peer.paths)), A.node.stats)
        A.node.send_frame(11, F13, path_id=0)
        self.assertTrue(wait(lambda: (10, 11, F13) in self.got))
        relay.close()
        self.assertTrue(wait(lambda: not peer.paths[0].up() and peer.best_path().pid == 1, 5), A.node.stats)
        A.node.send_frame(11, F19)
        self.assertTrue(wait(lambda: (10, 11, F19) in self.got))
        self.assertGreaterEqual(B.node.stats.get("path_learned", 0), 1)  # relay's address was learned


if __name__ == "__main__":
    unittest.main()
