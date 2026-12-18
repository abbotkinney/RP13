"""Scout: the headless BlueBox daemon.

  UDP ingress (default 127.0.0.1:9150, compatible with lweb13_bus): one 13-byte RP-13
  frame per datagram. The source address is the transport binding: a HELLO from an
  address binds that address to the HELLO's node ID for later frames that carry none.

  Every frame -> Receiver (reference UnifiedRP13Engine + burst staging) -> Exchange.

  HTTP (default 127.0.0.1:8767), read-only:
     GET /                 the map (web/index.html)
     GET /api/topology     current snapshot (JSON)
     GET /api/stream       Server-Sent Events, one snapshot per change
  Host and Origin are checked against an allow-list; there is no write endpoint.

  --demo runs a labelled simulation (no sockets needed for traffic) so the map has
  something to show. Simulated data is marked "simulated" in every snapshot.

Safe defaults: loopback binds only unless --udp-host/--http-host are given; binding
0.0.0.0 is refused. Stdlib only.
"""
from __future__ import annotations

import argparse
import json
import pathlib
import random
import socket
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from . import _VENDOR  # noqa: F401
import rp13_codec as codec
from .switchboard import Receiver, Switchboard
from .exchange import Operator

WEB = pathlib.Path(__file__).resolve().parent.parent / "web"


def _now_ms():
    return int(time.monotonic() * 1000)


class Scout:
    def __init__(self, anchors_bin: bytes, *, lease_ms=45_000, simulated=False):
        self.rx = Receiver(anchors_bin, peer_lease_ms=lease_ms)
        self.ex = Operator(host_id=0, lease_ms=lease_ms)
        self.bindings: dict = {}            # transport address -> node id (from admitted HELLO)
        self.lock = threading.Lock()
        self.changed = threading.Condition(self.lock)
        self.simulated = simulated
        self.stats = {"frames": 0, "admitted": 0, "dropped": 0}

    def ingest(self, frame: bytes, *, transport: str, addr, now_ms: int | None = None, via=None):
        now_ms = _now_ms() if now_ms is None else now_ms
        frame = bytes(frame)
        with self.lock:
            self.stats["frames"] += 1
            if len(frame) != codec.FRAME_SIZE:
                self.stats["dropped"] += 1
                return "malformed"
            d = codec.decode(frame, strict=False)
            peer = self.bindings.get((transport, addr))
            if d and d.get("opcode") == codec.OP_HELLO:
                peer = d["node_id"]
            res = self.rx.ingest(frame, now_ms=now_ms, peer_id=peer)
            if res == "staged":
                return "staged"
            ok = self.ex.observe(res, frame=frame, transport=transport, via=via, now_ms=now_ms)
            if ok and d and d.get("opcode") == codec.OP_HELLO:
                self.bindings[(transport, addr)] = d["node_id"]
            # flush a finished FAX burst into the map as evidence
            self.stats["admitted" if ok else "dropped"] += 1
            self.changed.notify_all()
            return res.reason if hasattr(res, "reason") else res

    def end_burst(self, peer_id, now_ms=None):
        with self.lock:
            r = self.rx.end_burst(peer_id, now_ms=_now_ms() if now_ms is None else now_ms)
            self.changed.notify_all()
            return r

    def snapshot(self, now_ms: int | None = None):
        with self.lock:
            now = _now_ms() if now_ms is None else now_ms
            self.rx.engine.state.expire(now)
            self.ex.expire(now)
            snap = self.ex.snapshot(now)
            fax = {str(k): bytes(v).hex() for k, v in self.rx.engine.state.fax.items()}
            snap.update(fax=fax, stats=dict(self.stats), simulated=self.simulated)
            return snap


# ---------------- UDP ingress ----------------
def serve_udp(scout: Scout, host: str, port: int):
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    s.bind((host, port))
    while True:
        data, addr = s.recvfrom(64)
        if len(data) == codec.FRAME_SIZE:
            scout.ingest(data, transport="udp", addr=addr)


# ---------------- HTTP (read-only) ----------------
def make_handler(scout: Scout, allowed_hosts: set):
    class H(BaseHTTPRequestHandler):
        server_version = "bluebox"
        sys_version = ""
        timeout = 15

        def log_message(self, fmt, *a):
            pass

        def _hdrs(self, code, ctype, n=None, extra=()):
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            if n is not None:
                self.send_header("Content-Length", str(n))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Content-Security-Policy",
                             "default-src 'self'; script-src 'self' 'unsafe-inline'; "
                             "style-src 'self' 'unsafe-inline'; connect-src 'self'; img-src 'self' data:")
            for k, v in extra:
                self.send_header(k, v)
            self.end_headers()

        def _ok_origin(self):
            host = (self.headers.get("Host") or "").lower()
            if host not in allowed_hosts:
                return False
            origin = self.headers.get("Origin")
            return origin is None or origin.lower() in {f"{sch}://{h}" for h in allowed_hosts for sch in ("http", "https")}

        def do_GET(self):
            if "?" in self.path or not self._ok_origin():
                return self._hdrs(403, "text/plain", 0)
            if self.path in ("/", "/index.html"):
                body = (WEB / "index.html").read_bytes()
                self._hdrs(200, "text/html; charset=utf-8", len(body)); self.wfile.write(body); return
            if self.path == "/api/topology":
                body = json.dumps(scout.snapshot()).encode()
                self._hdrs(200, "application/json", len(body)); self.wfile.write(body); return
            if self.path == "/api/stream":
                self._hdrs(200, "text/event-stream")
                last = -1
                try:
                    for _ in range(3600):
                        with scout.lock:
                            scout.changed.wait(timeout=2.0)
                        snap = scout.snapshot()
                        if snap["revision"] != last:
                            last = snap["revision"]
                            self.wfile.write(b"data: " + json.dumps(snap).encode() + b"\n\n")
                            self.wfile.flush()
                except (BrokenPipeError, ConnectionResetError, TimeoutError):
                    pass
                return
            self._hdrs(404, "text/plain", 0)

        def do_POST(self):
            self._hdrs(405, "text/plain", 0, [("Allow", "GET")])
        do_PUT = do_DELETE = do_PATCH = do_POST
    return H


# ---------------- demo (simulated) ----------------
def demo_loop(scout: Scout, anchors_bin: bytes, stop: threading.Event, seed=7):
    """Six simulated Venice nodes. Everything goes through the real engine."""
    rng = random.Random(seed)
    ahash = codec.anchors_crc32(anchors_bin)
    anchors = [(int.from_bytes(anchors_bin[i:i + 4], "big", signed=True),
                int.from_bytes(anchors_bin[i + 4:i + 8], "big", signed=True))
               for i in range(0, len(anchors_bin), 8)]
    base = anchors[len(anchors) // 2]
    caps = {11: codec.CAP_GPS | codec.CAP_RELAY | codec.CAP_TABLE, 12: codec.CAP_GPS | codec.CAP_FAX | codec.CAP_TABLE,
            13: codec.CAP_GPS | codec.CAP_WEB, 14: codec.CAP_GPS | codec.CAP_RELAY,
            15: codec.CAP_GPS, 16: codec.CAP_GPS | codec.CAP_FAX}
    where = {n: (base[0] + rng.randint(-60000, 60000), base[1] + rng.randint(-60000, 60000)) for n in caps}
    tx = {"lora": [11, 12, 14, 15], "ble": [12, 13, 16], "udp": [11, 13]}
    relays = {15: 14, 16: 12}                     # heard only via a relay
    tick = 0
    while not stop.is_set():
        tick += 1
        for n, c in caps.items():
            for t, members in tx.items():
                if n not in members or rng.random() < 0.15:
                    continue
                addr = (t, n)
                via = relays.get(n)
                scout.ingest(codec.pack_hello(n, c, ahash, tick * 5), transport=t, addr=addr, via=via)
                lat, lon = where[n]
                lat += rng.randint(-300, 300); lon += rng.randint(-300, 300)
                scout.ingest(codec.pack_keyframe(n, lat, lon, tick & 0xFFFF), transport=t, addr=addr, via=via)
                scout.ex.expect(0 if via is None else via, n, t, 2)
        if tick % 4 == 1:
            sb = Switchboard(12, anchors_bin, caps[12])
            img = bytearray(600)
            for r in range(60):
                for x in range(80):
                    if (x // 8 + r // 8 + tick) % 2 == 0:
                        img[r * 10 + x // 8] |= 0x80 >> (x % 8)
            plan = sb.plan_image(0, bytes(img))
            for f in plan.frames:
                scout.ingest(f, transport="ble", addr=("ble", 12))
            scout.end_burst(12)
        stop.wait(2.0)


def load_anchors(path: str | None) -> bytes:
    if path:
        return pathlib.Path(path).read_bytes()
    # default: a small grid around Venice Beach (34.0-ish, -118.47)
    out = b""
    for r in range(8):
        for c in range(8):
            out += codec.pack_anchor(339800000 + r * 45000, -1184900000 + c * 54000)
    return out


def main(argv=None):
    ap = argparse.ArgumentParser(description="BlueBox scout (headless topology daemon)")
    ap.add_argument("--anchors", help="anchors.bin (8-byte lat_e7/lon_e7 records)")
    ap.add_argument("--udp-host", default="127.0.0.1"); ap.add_argument("--udp-port", type=int, default=9150)
    ap.add_argument("--http-host", default="127.0.0.1"); ap.add_argument("--http-port", type=int, default=8767)
    ap.add_argument("--no-udp", action="store_true")
    ap.add_argument("--demo", action="store_true", help="run a labelled simulation")
    ap.add_argument("--allow-host", action="append", default=[])
    a = ap.parse_args(argv)
    for h in (a.udp_host, a.http_host):
        if h in ("0.0.0.0", "::", ""):
            sys.exit("Refusing to bind every interface. Give a specific private address.")
    anchors = load_anchors(a.anchors)
    scout = Scout(anchors, simulated=a.demo)
    stop = threading.Event()
    if not a.no_udp:
        threading.Thread(target=serve_udp, args=(scout, a.udp_host, a.udp_port), daemon=True).start()
    if a.demo:
        threading.Thread(target=demo_loop, args=(scout, anchors, stop), daemon=True).start()
    hosts = {f"127.0.0.1:{a.http_port}", f"localhost:{a.http_port}", f"{a.http_host}:{a.http_port}"}
    hosts |= {h.lower() for h in a.allow_host}
    hosts |= {h.split(":")[0] for h in a.allow_host if ":" not in h} | {h.lower() for h in a.allow_host}
    srv = ThreadingHTTPServer((a.http_host, a.http_port), make_handler(scout, hosts))
    srv.daemon_threads = True
    print(f"BlueBox scout: map http://{a.http_host}:{a.http_port}/  "
          f"udp {'off' if a.no_udp else f'{a.udp_host}:{a.udp_port}'}"
          f"{'  [DEMO: simulated traffic]' if a.demo else ''}", flush=True)
    try:
        srv.serve_forever()
    finally:
        stop.set()


if __name__ == "__main__":
    main()
