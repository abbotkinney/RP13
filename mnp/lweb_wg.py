#!/usr/bin/env python3
"""lweb-wg: the node's WireGuard link ("smart WireGuard" NAT-punching link in the user's
Harmony docs; on the wire it is plain WireGuard plus a tiny JSON endpoint exchange,
NOT MNP - RP13's 0x4D is a JSON topology bundle, so the MNP name is not used on the wire).

Only runs when the image is built with lweb.wireguard.enable = true (off by default).

  * Key: Curve25519 private key from the kernel RNG on first boot, stored base64 in
    $LWEB_STATE/wg_x25519.key (0600) next to the node identity; wipe -> new key.
    Only the public key is ever printed.
  * Interface binding: the uplink NIC is moved into a private network namespace
    `lwebwan`; wg0 is CREATED there (so its UDP socket lives there, the only other
    interface in that namespace being the NIC) and then MOVED into the main namespace.
    The main namespace therefore has no UDP socket at all, and lweb-health's
    wildcard_binds check stays `none`.
  * Allowlist: peers are configured by public key only; WireGuard drops every packet
    that does not authenticate as one of them. Nothing can add a peer at runtime.
  * Hole punching: every node keeps a WireGuard session with a rendezvous peer (one of
    the user's own nodes, `serve_rendezvous`), which learns each peer's reflexive
    (NAT-mapped) endpoint from its own handshakes and hands the list out over the
    tunnel (UDP <rendezvous wg ip>:9131, only to allowlisted peers). Each node then
    points its peer at that endpoint; both sides send, the NAT mappings open and the
    peers talk directly. The rendezvous relays no data (no forwarding, AllowedIPs are /32).

Config: JSON at fw_cfg opt/lweb/wg (or $LWEB_WG_CONFIG):
  {"mode": "keygen"}  or
  {"nic_mac": "02:..", "nic_addr": "192.168.1.10/24", "gateway": "192.168.1.1",
   "wg_addr": "10.77.0.2/24", "listen_port": 9130, "keepalive": 5,
   "peers": [{"name": "r", "pub": "<b64>", "wg_ip": "10.77.0.1", "endpoint": "10.99.0.1:9130"}, ...],
   "rendezvous": "10.77.0.1" | null, "serve_rendezvous": false, "test": "a"|"b"|"r"}
"""
from __future__ import annotations

import base64
import ipaddress
import json
import os
import pathlib
import socket
import subprocess
import sys
import threading
import time

from lweb_common import STATE, console, write_status

KEY = STATE / "wg_x25519.key"
CFG_FW = "/sys/firmware/qemu_fw_cfg/by_name/opt/lweb/wg/raw"
NS = "lwebwan"
IF = "wg0"
RV_PORT = 9131


def _sd_notify(message: bytes) -> None:
    """Send a systemd datagram notification without importing the seal subsystem."""
    address = os.environ.get("NOTIFY_SOCKET")
    if not address:
        return
    if address.startswith("@"):
        address = "\0" + address[1:]
    sock = socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM)
    try:
        sock.connect(address)
        sock.sendall(message)
    finally:
        sock.close()


def sh(*args, check=True, ns=None):
    cmd = (["ip", "netns", "exec", ns] if ns else []) + list(args)
    r = subprocess.run(cmd, capture_output=True, text=True)
    if check and r.returncode != 0:
        raise RuntimeError(f"{' '.join(cmd)}: {r.stderr.strip()}")
    return r.stdout


def load_or_create_key() -> tuple[str, str, str]:
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric.x25519 import X25519PrivateKey
    if KEY.exists():
        st = KEY.stat()
        if st.st_mode & 0o077:
            raise RuntimeError("wg key mode is not 0600")
        raw = base64.b64decode(KEY.read_text().strip(), validate=True)
        if len(raw) != 32:
            raise RuntimeError("wg key has the wrong length")
        sk, status = X25519PrivateKey.from_private_bytes(raw), "loaded"
    else:
        sk = X25519PrivateKey.from_private_bytes(os.urandom(32))
        raw = sk.private_bytes(serialization.Encoding.Raw, serialization.PrivateFormat.Raw,
                               serialization.NoEncryption())
        tmp = str(KEY) + ".tmp"
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w") as f:
            f.write(base64.b64encode(raw).decode() + "\n")
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, KEY)
        status = "generated"
    pub = sk.public_key().public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)
    return status, base64.b64encode(pub).decode(), str(KEY)


def load_cfg():
    p = os.environ.get("LWEB_WG_CONFIG") or CFG_FW
    try:
        return json.loads(pathlib.Path(p).read_text())
    except (OSError, ValueError):
        return None


def nic_by_mac(mac: str) -> str:
    for d in pathlib.Path("/sys/class/net").iterdir():
        try:
            if (d / "address").read_text().strip().lower() == mac.lower():
                return d.name
        except OSError:
            pass
    raise RuntimeError(f"no NIC with mac {mac}")


def wg_dump() -> dict:
    """pub -> {endpoint, handshake, rx, tx} from `wg show wg0 dump`."""
    out = {}
    for ln in sh("wg", "show", IF, "dump").splitlines()[1:]:
        f = ln.split("\t")
        out[f[0]] = {"endpoint": None if f[2] == "(none)" else f[2], "allowed": f[3],
                     "handshake": int(f[4]), "rx": int(f[5]), "tx": int(f[6])}
    return out


def setup(cfg: dict, keyfile: str):
    for i in range(100):  # the NIC appears via virtio-mmio; give udev a moment
        try:
            nic = nic_by_mac(cfg["nic_mac"])
            break
        except RuntimeError:
            time.sleep(0.1)
    else:
        nic = nic_by_mac(cfg["nic_mac"])
    sh("ip", "netns", "add", NS)
    sh("ip", "link", "set", nic, "netns", NS)
    sh("ip", "link", "set", "lo", "up", ns=NS)
    sh("ip", "addr", "add", cfg["nic_addr"], "dev", nic, ns=NS)
    sh("ip", "link", "set", nic, "up", ns=NS)
    if cfg.get("gateway"):
        sh("ip", "route", "add", "default", "via", cfg["gateway"], ns=NS)
    # create in lwebwan (socket stays there), then move the interface to the main namespace
    sh("ip", "link", "add", IF, "type", "wireguard", ns=NS)
    sh("ip", "link", "set", IF, "netns", "1", ns=NS)
    args = ["wg", "set", IF, "private-key", keyfile, "listen-port", str(int(cfg.get("listen_port", 9130)))]
    for p in cfg.get("peers", []):
        ip = ipaddress.ip_address(p["wg_ip"])
        args += ["peer", p["pub"], "allowed-ips", f"{ip}/32",
                 "persistent-keepalive", str(int(cfg.get("keepalive", 5)))]
        if p.get("endpoint"):
            args += ["endpoint", p["endpoint"]]
    sh(*args)
    sh("ip", "addr", "add", cfg["wg_addr"], "dev", IF)
    sh("ip", "link", "set", IF, "up")
    return nic


def rendezvous_server(my_ip: str, peers: list):
    """Answer allowlisted peers (by their tunnel source address) with the reflexive
    endpoints this node has seen in its own WireGuard handshakes."""
    allowed = {p["wg_ip"]: p["pub"] for p in peers}
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    s.bind((my_ip, RV_PORT))  # tunnel address only, never 0.0.0.0
    served = set()
    while True:
        data, src = s.recvfrom(512)
        if src[0] not in allowed:
            continue
        try:
            q = json.loads(data)
        except ValueError:
            continue
        if q.get("q") != "ep":
            continue
        d = wg_dump()
        eps = {pub: d[pub]["endpoint"] for pub in allowed.values()
               if pub in d and d[pub]["endpoint"] and d[pub]["handshake"] > 0}
        s.sendto(json.dumps({"ep": eps}).encode(), src)
        if src[0] not in served:
            served.add(src[0])
            console(f"WG rendezvous served endpoints to {src[0]} ({len(eps)} known)")


def rendezvous_client(my_ip: str, rv_ip: str, peers: list, rv_pub: str):
    mine = {p["pub"] for p in peers if p["pub"] != rv_pub}
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    s.bind((my_ip, 0))  # tunnel address only; an unbound sendto() would bind 0.0.0.0
    s.settimeout(2)
    applied = {}
    while True:
        try:
            s.sendto(b'{"q":"ep"}', (rv_ip, RV_PORT))
            eps = json.loads(s.recv(4096)).get("ep", {})
        except (OSError, ValueError):
            eps = {}
        for pub, ep in eps.items():
            if pub in mine and applied.get(pub) != ep:  # allowlisted peers only
                sh("wg", "set", IF, "peer", pub, "endpoint", ep)
                applied[pub] = ep
                console(f"WG punch peer={pub[:8]} endpoint={ep} (from rendezvous)")
        time.sleep(2)


def main() -> int:
    STATE.mkdir(parents=True, exist_ok=True)
    status, pub, keyfile = load_or_create_key()
    cfg = load_cfg()
    console(f"WG key {status} pubkey={pub}")
    if not cfg or cfg.get("mode") == "keygen":
        write_status("wg", {"state": "keygen" if cfg else "unconfigured", "pub": pub})
        console("WG enabled, no link configured (no interface, no socket)")
        _sd_notify(b"READY=1")
        return 0
    nic = setup(cfg, keyfile)
    my_ip = cfg["wg_addr"].split("/")[0]
    console(f"WG up if={IF} addr={cfg['wg_addr']} socket_netns={NS} nic={nic}:{cfg['nic_addr']} "
            f"udp={cfg.get('listen_port', 9130)} peers={len(cfg.get('peers', []))}")
    write_status("wg", {"state": "up", "pub": pub, "addr": my_ip, "netns": NS, "nic": nic,
                        "peers": [{k: p.get(k) for k in ('name', 'pub', 'wg_ip')} for p in cfg.get("peers", [])],
                        "rendezvous": cfg.get("rendezvous"), "test": cfg.get("test")})
    from lweb_seal import _sd_notify
    _sd_notify(b"READY=1")
    threads = []
    if cfg.get("serve_rendezvous"):
        threads.append(threading.Thread(target=rendezvous_server, args=(my_ip, cfg["peers"]), daemon=True))
    if cfg.get("rendezvous"):
        rv_pub = next((p["pub"] for p in cfg["peers"] if p["wg_ip"] == cfg["rendezvous"]), None)
        threads.append(threading.Thread(target=rendezvous_client,
                                        args=(my_ip, cfg["rendezvous"], cfg["peers"], rv_pub), daemon=True))
    for t in threads:
        t.start()
    while True:
        time.sleep(3600)


if __name__ == "__main__":
    sys.exit(main())
