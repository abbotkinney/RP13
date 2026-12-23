#!/usr/bin/env python3
"""lweb-mnpotest: in-guest proof of the MNP overlay transport (wire v3, lweb_mnpo.py).

Runs in its own private network namespace (systemd PrivateNetwork: loopback only), so the
three test peers on 127.0.0.1 can reach nothing but each other. Peer A signs with the node's
real Ed25519 identity key. Checks: a wildcard bind is refused, three peers reach a full mesh of
sessions, 13/19-byte frames cross every pair, a path through a forwarder fails over to the
direct path when the forwarder dies, old wire v2 is rejected, a replayed frame is rejected and
random/truncated datagrams never get through. All sockets are closed before it exits.
"""
import os
import random
import socket
import sys
import threading
import time

from lweb_common import STATE, console, read_status, write_status

import lweb_mnpo as M
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey


def wait(cond, t=8.0):
    end = time.time() + t
    while time.time() < end:
        if cond():
            return True
        time.sleep(0.02)
    return bool(cond())


class Fwd:
    def __init__(self, target):
        self.front = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.back = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.front.bind(("127.0.0.1", 0))
        self.back.bind(("127.0.0.1", 0))
        self.port, self.target, self.client, self.on = self.front.getsockname()[1], target, None, True
        for s in (self.front, self.back):
            s.settimeout(0.05)
        threading.Thread(target=self.loop, daemon=True).start()

    def loop(self):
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


def main() -> int:
    results = []

    def check(name, ok, detail=""):
        results.append(bool(ok))
        console(f"MNPOTEST {'ok' if ok else 'FAIL'} {name}{(' ' + detail) if detail else ''}")

    nodes, fwd = {}, None
    try:
        try:
            M.UdpNode(1, Ed25519PrivateKey.generate(), "0.0.0.0", 0)
            check("wildcard_bind_refused", False)
        except M.BindRefused:
            check("wildcard_bind_refused", True)

        ident = M.load_node_identity(STATE)
        pub = M.raw_pub(ident).hex()
        check("node_identity_key_used", pub == (read_status("identity") or {}).get("pub"), f"pub={pub[:16]}")
        keys = {10: ident, 11: Ed25519PrivateKey.generate(), 12: Ed25519PrivateKey.generate()}
        got = []
        for b, k in keys.items():
            nodes[b] = M.UdpNode(b, k, "127.0.0.1", 0, hello_interval=0.2, probe_interval=0.2,
                                 on_frame=lambda s, f, p, me=b: got.append((s, me, f, p)))
        fwd = Fwd(("127.0.0.1", nodes[11].addr[1]))
        for b, u in nodes.items():
            for o, v in nodes.items():
                if o == b:
                    continue
                eps = [f"127.0.0.1:{v.addr[1]}"]
                if (b, o) == (10, 11):
                    eps = [f"127.0.0.1:{fwd.port}"] + eps  # A->B: path 0 via forwarder, path 1 direct
                u.node.add_peer(o, M.raw_pub(keys[o]).hex(), eps)
        for u in nodes.values():
            u.start()
        ok = wait(lambda: all(p.session for u in nodes.values() for p in u.node.peers.values()))
        check("three_peer_mesh_sessions", ok and all(
            nodes[b].node.peers[o].session.sid == nodes[o].node.peers[b].session.sid
            for b in nodes for o in nodes[b].node.peers), f"binds={[u.addr for u in nodes.values()]}")
        sent = set()
        for b, u in nodes.items():
            for o in u.node.peers:
                f = os.urandom(13 if (b + o) % 2 else 19)
                u.node.send_frame(o, f, path_id=1 if (b, o) == (10, 11) else None)
                sent.add((b, o, f))
        check("frames_delivered_all_pairs", wait(lambda: {g[:3] for g in got} >= sent), f"n={len(sent)}")

        pa = nodes[10].node.peers[11]
        check("multipath_both_paths_up", wait(lambda: all(p.up() for p in pa.paths)),
              f"paths={[(p.pid, p.addr[1]) for p in pa.paths]}")
        f0 = os.urandom(19)
        nodes[10].node.send_frame(11, f0, path_id=0)
        check("frame_via_forwarder_path0", wait(lambda: any(g[2] == f0 for g in got)))
        fwd.close()
        fwd = None
        check("failover_to_direct_path", wait(lambda: not pa.paths[0].up() and pa.best_path().pid == 1),
              f"misses={pa.paths[0].misses}")
        f1 = os.urandom(13)
        nodes[10].node.send_frame(11, f1)
        check("frame_after_failover", wait(lambda: any(g[2] == f1 for g in got)))

        B = nodes[11].node
        src = nodes[10].addr
        check("old_wire_v2_rejected",
              B.handle(b"MNPO\x02\x01\x00\x0a" + bytes(120), src) == "old_wire_v2")
        cap = []
        A = nodes[10].node
        with A.lock:
            real = A.sendto
            A.sendto = lambda d, a: cap.append((d, a))
            A.send_frame(11, os.urandom(13), path_id=1)
            A.sendto = real
        d = cap[0][0]
        first, second = B.handle(d, src), B.handle(d, src)
        check("replayed_frame_rejected", first is None and second == "replay", f"{first}/{second}")
        rnd = random.Random(7)
        n0 = len(got)
        bad = 0
        for i in range(5000):
            if i % 2:
                x = bytearray(d)
                x[rnd.randrange(len(x))] ^= 1 << rnd.randrange(8)
                x = bytes(x)
            else:
                x = d[:rnd.randrange(len(d))] if i % 4 == 0 else rnd.randbytes(rnd.randint(0, 200))
            r = B.handle(x, src)
            bad += r is None or r.startswith("internal")
        check("fuzz_5000_rejected", bad == 0 and len(got) == n0, f"accepted_or_crashed={bad}")
    except Exception as e:  # report, never hang the boot
        check("exception", False, repr(e))
    finally:
        if fwd:
            fwd.close()
        for u in nodes.values():
            u.stop()
    passed, total = sum(results), len(results)
    verdict = "PASS" if passed == total else "FAIL"
    console(f"MNPOTEST {verdict} {passed}/{total} wire=v{M.WIRE_VERSION}")
    write_status("mnpotest", {"verdict": verdict, "pass": passed, "total": total, "wire": M.WIRE_VERSION})
    return 0 if verdict == "PASS" else 1


if __name__ == "__main__":
    sys.exit(main())
