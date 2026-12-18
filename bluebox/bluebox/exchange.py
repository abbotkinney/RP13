"""Exchange (the Operator): the headless map of who is out there and how much each node can carry.

Everything here is evidence. A node exists because the reference engine admitted a
frame from it. A link exists because a frame arrived over a transport from a peer.
Scores are computed from that evidence only; nothing is invented when it's missing.

Score (0..100) = capabilities 30 + freshness 25 + links 25 + steadiness 20
  capabilities : RELAY 10, FAX 6, TABLE 6, WEB 4, GPS 4
  freshness    : 25 at last-seen now, linear to 0 at lease expiry
  links        : up to 15 for neighbours (5 each), up to 10 for transport diversity
  steadiness   : delivery ratio on its best link * 12 + uptime (log) up to 8

Roles: relay (RELAY cap, score >= 55, 2+ neighbours), fax-hub (FAX + TABLE),
gateway (seen on an IP and a radio/audio transport), leaf (everything else).

Predictions (labelled as predictions, never written back as facts):
  * single points of failure: articulation points of the link graph
  * suggested links: two nodes with GPS within `near_m` and no link between them
  * at-risk: nodes whose lease runs out within 20% of its length
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field

from . import _VENDOR  # noqa: F401
import rp13_codec as codec

CAP_WEIGHTS = {codec.CAP_RELAY: 10, codec.CAP_FAX: 6, codec.CAP_TABLE: 6,
               codec.CAP_WEB: 4, codec.CAP_GPS: 4}
CAP_NAMES = {codec.CAP_GPS: "GPS", codec.CAP_TABLE: "TABLE", codec.CAP_FAX: "FAX",
             codec.CAP_WEB: "WEB", codec.CAP_RELAY: "RELAY"}
IP_TRANSPORTS = {"udp", "tcp", "websocket", "reticulum", "tailscale"}
RF_TRANSPORTS = {"lora", "ble", "audio", "serial", "wifi-aware"}


@dataclass
class Node:
    node_id: int
    caps: int = 0
    table_hash: int = 0
    uptime_s: int = 0
    first_seen_ms: int = 0
    last_seen_ms: int = 0
    lat: float | None = None
    lon: float | None = None
    transports: set = field(default_factory=set)


@dataclass
class Link:
    a: int            # receiving side (this host is node 0 unless told otherwise)
    b: int
    transport: str
    heard: int = 0
    expected: int = 0
    last_ms: int = 0
    rtt_ms: list = field(default_factory=list)

    @property
    def delivery(self) -> float | None:
        return (self.heard / self.expected) if self.expected else None


def _haversine_m(lat1, lon1, lat2, lon2):
    r = 6_371_000.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = p2 - p1, math.radians(lon2 - lon1)
    h = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.asin(math.sqrt(h))


class Operator:
    def __init__(self, *, host_id: int = 0, lease_ms: int = 45_000, near_m: float = 800.0):
        self.host_id, self.lease_ms, self.near_m = host_id, lease_ms, near_m
        self.nodes: dict[int, Node] = {}
        self.links: dict[tuple, Link] = {}
        self.hops: dict[tuple, dict] = {}   # (from, to) -> directed evidence from delivery reports
        self.revision = 0

    # ---------------- evidence in ----------------
    def observe(self, engine_result, *, frame: bytes, transport: str, via: int | None, now_ms: int):
        """Feed one engine result. Only accepted+applied frames become evidence."""
        outcome = getattr(engine_result, "outcome", None)
        if not getattr(engine_result, "accepted", False) or outcome is None or not outcome.applied:
            return False
        nid = outcome.node_id
        if nid is None:
            return False
        n = self.nodes.get(nid) or Node(nid, first_seen_ms=now_ms)
        self.nodes[nid] = n
        n.last_seen_ms = now_ms
        n.transports.add(transport)
        d = codec.decode(bytes(frame), strict=False) or {}
        if d.get("opcode") == codec.OP_HELLO:
            n.caps, n.table_hash, n.uptime_s = d["caps_mask"], d["table_hash"], d["uptime_s"]
        point = outcome.value if isinstance(outcome.value, tuple) and len(outcome.value) == 3 else None
        if point and d.get("opcode") in (codec.OP_KEYFRAME, codec.OP_TABLE_PTR):
            n.lat, n.lon = point[0] / 1e7, point[1] / 1e7
        a = self.host_id if via is None else via
        if a != nid:
            key = (min(a, nid), max(a, nid), transport)
            ln = self.links.get(key) or Link(key[0], key[1], transport)
            self.links[key] = ln
            ln.heard += 1
            ln.expected = max(ln.expected, ln.heard)
            ln.last_ms = now_ms
        self.revision += 1
        return True

    def expect(self, a: int, b: int, transport: str, n: int = 1):
        """Record that n frames were expected on a link (e.g. from a beacon schedule)."""
        key = (min(a, b), max(a, b), transport)
        ln = self.links.get(key) or Link(key[0], key[1], transport)
        self.links[key] = ln
        ln.expected += n

    def rtt(self, a: int, b: int, transport: str, ms: float):
        key = (min(a, b), max(a, b), transport)
        if key in self.links:
            self.links[key].rtt_ms = (self.links[key].rtt_ms + [float(ms)])[-16:]

    def observe_path(self, path: list, *, now_ms: int):
        """Record a delivery report's forward path (sender, relays..., destination) as
        directed hops. Direction matters: a link can carry one way and not the other.
        This is reported evidence (relay ids are claims in RP-13 v1); it never creates
        a node, and a missing report is never counted against anything."""
        for a, b in zip(path, path[1:]):
            h = self.hops.setdefault((a, b), {"reports": 0, "last_ms": 0})
            h["reports"] += 1
            h["last_ms"] = now_ms
        self.revision += 1

    def expire(self, now_ms: int):
        gone = [k for k, n in self.nodes.items() if now_ms - n.last_seen_ms >= self.lease_ms]
        for k in gone:
            del self.nodes[k]
        for key in [k for k in self.links if k[0] in gone or k[1] in gone]:
            del self.links[key]
        for key in [k for k, h in self.hops.items() if now_ms - h["last_ms"] >= 4 * self.lease_ms]:
            del self.hops[key]
        if gone:
            self.revision += 1
        return gone

    # ---------------- analysis ----------------
    def neighbours(self, nid: int) -> set:
        out = set()
        for (a, b, _t) in self.links:
            if a == nid: out.add(b)
            elif b == nid: out.add(a)
        return out

    def score(self, nid: int, now_ms: int) -> dict:
        n = self.nodes[nid]
        caps = sum(w for bit, w in CAP_WEIGHTS.items() if n.caps & bit)
        age = max(0, now_ms - n.last_seen_ms)
        fresh = 25 * max(0.0, 1 - age / self.lease_ms)
        nb = self.neighbours(nid)
        trans = {t for (a, b, t) in self.links if nid in (a, b)} | n.transports
        links = min(15, 5 * len(nb)) + min(10, 5 * max(0, len(trans) - 1) + (5 if trans else 0))
        deliveries = [ln.delivery for k, ln in self.links.items() if nid in k[:2] and ln.delivery is not None]
        steady = 12 * max(deliveries) if deliveries else 0
        steady += min(8, 2 * math.log2(1 + n.uptime_s / 60)) if n.uptime_s else 0
        total = round(caps + fresh + links + steady, 1)
        return {"total": total, "capabilities": caps, "freshness": round(fresh, 1),
                "links": links, "steadiness": round(steady, 1)}

    def role(self, nid: int, total: float) -> str:
        n = self.nodes[nid]
        trans = {t for (a, b, t) in self.links if nid in (a, b)} | n.transports
        if (trans & IP_TRANSPORTS) and (trans & RF_TRANSPORTS):
            return "gateway"
        if n.caps & codec.CAP_RELAY and total >= 55 and len(self.neighbours(nid)) >= 2:
            return "relay"
        if n.caps & codec.CAP_FAX and n.caps & codec.CAP_TABLE:
            return "fax-hub"
        return "leaf"

    def articulation_points(self) -> list:
        adj = {}
        for (a, b, _t) in self.links:
            adj.setdefault(a, set()).add(b); adj.setdefault(b, set()).add(a)
        disc, low, out, t = {}, {}, set(), [0]

        def dfs(u, parent):
            disc[u] = low[u] = t[0]; t[0] += 1
            kids = 0
            for v in adj.get(u, ()):
                if v not in disc:
                    kids += 1; dfs(v, u)
                    low[u] = min(low[u], low[v])
                    if parent is not None and low[v] >= disc[u]:
                        out.add(u)
                elif v != parent:
                    low[u] = min(low[u], disc[v])
            if parent is None and kids > 1:
                out.add(u)
        for u in sorted(adj):
            if u not in disc:
                dfs(u, None)
        return sorted(out)

    def suggested_links(self) -> list:
        geo = [n for n in self.nodes.values() if n.lat is not None]
        linked = {(a, b) for (a, b, _t) in self.links}
        out = []
        for i, x in enumerate(geo):
            for y in geo[i + 1:]:
                pair = (min(x.node_id, y.node_id), max(x.node_id, y.node_id))
                if pair in linked:
                    continue
                d = _haversine_m(x.lat, x.lon, y.lat, y.lon)
                if d <= self.near_m:
                    out.append({"a": pair[0], "b": pair[1], "distance_m": round(d), "kind": "prediction"})
        return sorted(out, key=lambda r: r["distance_m"])

    def snapshot(self, now_ms: int) -> dict:
        nodes = []
        for nid in sorted(self.nodes):
            n, s = self.nodes[nid], self.score(nid, now_ms)
            left = self.lease_ms - (now_ms - n.last_seen_ms)
            nodes.append({"id": nid, "caps": [name for bit, name in CAP_NAMES.items() if n.caps & bit],
                          "score": s, "role": self.role(nid, s["total"]),
                          "lat": n.lat, "lon": n.lon, "transports": sorted(n.transports),
                          "last_seen_ms": n.last_seen_ms, "lease_left_ms": max(0, left),
                          "at_risk": left <= 0.2 * self.lease_ms, "evidence": "engine-admitted"})
        links = [{"a": ln.a, "b": ln.b, "transport": ln.transport, "heard": ln.heard,
                  "delivery": None if ln.delivery is None else round(ln.delivery, 3),
                  "rtt_ms": round(sum(ln.rtt_ms) / len(ln.rtt_ms), 1) if ln.rtt_ms else None,
                  "last_ms": ln.last_ms, "evidence": "observed"}
                 for ln in sorted(self.links.values(), key=lambda l: (l.a, l.b, l.transport))]
        hops = [{"from": a, "to": b, "reports": h["reports"], "last_ms": h["last_ms"],
                 "evidence": "delivery-report"} for (a, b), h in sorted(self.hops.items())]
        return {"schema": "bluebox.topology/1", "revision": self.revision, "now_ms": now_ms,
                "host_id": self.host_id, "nodes": nodes, "links": links, "directed_hops": hops,
                "predictions": {"single_points_of_failure": self.articulation_points(),
                                "suggested_links": self.suggested_links()},
                "note": "Scores and predictions come only from admitted frames and observed links. "
                        "RP-13 v1 is unauthenticated: node IDs are claims, not identity."}
