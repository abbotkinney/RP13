"""SoCal crawl: build the BlueBox path map from public, third-party transmitter data.

Receive-only. Nothing here transmits. Every node is marked third-party; every link that
was not directly observed is marked "inferred".

Sources (fetched fresh unless cached files are given):
  meshtastic  https://meshmap.net/nodes.json           (MQTT map reports)
  meshcore    https://map.meshcore.io/api/v1/nodes     (adverts uploaded to the MeshCore map)
  aprs        APRS-IS read-only (pass -1), a short listen; fixed stations only
  nwr         NOAA Weather Radio transmitters (FCC antenna sites via radiostation.info)

Privacy: personal devices (Meshtastic clients, MeshCore companions) are rounded to
~1 km and shown without names; moving APRS stations (cars, phones) are dropped.
Infrastructure (routers, repeaters, digipeaters, iGates, weather/NWR sites) keeps its
published name and position.

Links ("pathways"):
  observed  APRS packet heard on RF by an iGate that is itself on the map (qAR/qAO).
  inferred  same network and same radio settings, within a plausible range for the
            two node roles (hilltop infrastructure reaches further than a handheld).
The map runs shortest-path routing over this graph; that is the topology as router.
"""
from __future__ import annotations
import datetime, json, math, pathlib, re, socket, sys, time, urllib.request

BBOX = (32.5, 35.8, -121.0, -114.1)          # lat_min, lat_max, lon_min, lon_max
MAX_AGE_DAYS = 14

def inside(la, lo):
    return BBOX[0] <= la <= BBOX[1] and BBOX[2] <= lo <= BBOX[3]

def km(a, b):
    R = 6371.0
    p1, p2 = math.radians(a[0]), math.radians(b[0])
    dp, dl = p2 - p1, math.radians(b[1] - a[1])
    h = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * R * math.asin(math.sqrt(h))

def get_json(url, timeout=90):
    req = urllib.request.Request(url, headers={"User-Agent": "BlueBox-crawl/0.1 (receive-only map)"})
    return json.load(urllib.request.urlopen(req, timeout=timeout))


# ---------------- sources ----------------
def meshtastic(data, now):
    out = []
    for nid, n in data.items():
        la, lo = n.get("latitude"), n.get("longitude")
        if la is None or lo is None:
            continue
        la, lo = la / 1e7, lo / 1e7
        if not inside(la, lo):
            continue
        seen = max([v for v in (n.get("lastMapReport"), n.get("lastPosition"), n.get("lastDeviceMetrics"))
                    if isinstance(v, (int, float))] or [0])
        if now - seen > MAX_AGE_DAYS * 86400:
            continue
        role = n.get("role") or "CLIENT"
        infra = role.startswith("ROUTER") or role == "REPEATER"
        preset = n.get("modemPreset")
        out.append(dict(
            id=f"mt:{nid}", net="meshtastic", infra=infra,
            name=(n.get("longName") or n.get("shortName") or nid) if infra else (n.get("shortName") or "node"),
            kind=role.lower(), lat=round(la, 4 if infra else 2), lon=round(lo, 4 if infra else 2),
            radio=preset or "LONG_FAST", radio_assumed=preset is None,
            detail=n.get("hwModel"), seen=int(seen)))
    return out

def meshcore(data, now):
    out = []
    kinds = {1: "companion", 2: "repeater", 3: "room server", 4: "sensor"}
    for n in data:
        la, lo = n.get("adv_lat"), n.get("adv_lon")
        if la is None or lo is None or (la == 0 and lo == 0) or not inside(la, lo):
            continue
        try:
            t = datetime.datetime.fromisoformat(str(n.get("last_advert")).replace("Z", "+00:00")).timestamp()
        except ValueError:
            continue
        if now - t > MAX_AGE_DAYS * 86400:
            continue
        kind = kinds.get(n.get("type"), "node")
        infra = kind in ("repeater", "room server")
        p = n.get("params") or {}
        out.append(dict(
            id=f"mc:{n['public_key'][:16]}", net="meshcore", infra=infra,
            name=n.get("adv_name") if infra else "companion", kind=kind,
            lat=round(la, 4 if infra else 2), lon=round(lo, 4 if infra else 2),
            radio=f"{p.get('freq')} MHz SF{p.get('sf')} BW{p.get('bw')}", radio_assumed=False,
            detail=None, seen=int(t)))
    return out

POS = re.compile(r"[!=/@](?:\d{6}[hz/])?(\d{2})(\d{2}\.\d{2})([NS])(.)(\d{3})(\d{2}\.\d{2})([EW])(.)")

def aprs_listen(seconds=90):
    s = socket.create_connection(("rotate.aprs2.net", 14580), timeout=15)
    s.sendall(b"user N0CALL pass -1 vers BlueBox-crawl 0.1 filter a/35.8/-121.0/32.5/-114.1\r\n")
    s.settimeout(5)
    buf, t0 = b"", time.time()
    while time.time() - t0 < seconds:
        try:
            c = s.recv(65536)
            if not c:
                break
            buf += c
        except socket.timeout:
            pass
    s.close()
    return buf.decode("latin1").splitlines()

def aprs(lines, now):
    st = {}
    for l in lines:
        if l.startswith("#") or ">" not in l or ":" not in l:
            continue
        head, body = l.split(":", 1)
        src, path = head.split(">")[0], head.split(">")[1].split(",")
        m = POS.search(body[:40])
        if not m:
            continue
        la = (int(m[1]) + float(m[2]) / 60) * (-1 if m[3] == "S" else 1)
        lo = (int(m[5]) + float(m[6]) / 60) * (-1 if m[7] == "W" else 1)
        if not inside(la, lo):
            continue
        sym = m[8]
        comment = body[m.end():m.end() + 60]
        digi = sym in "#&" or re.search(r"digi|igate", comment, re.I) is not None
        kind = "digipeater/iGate" if digi else {"_": "weather station", "r": "repeater"}.get(sym)
        if kind is None:
            continue                     # moving or personal stations are left off
        q = [p for p in path if p.startswith("q")]
        heard_by = path[path.index(q[0]) + 1] if q and q[0] in ("qAR", "qAO") and path.index(q[0]) + 1 < len(path) else None
        st[src] = dict(id=f"ap:{src}", net="aprs", infra=True, name=src, kind=kind,
                       lat=round(la, 4), lon=round(lo, 4), radio="144.390 MHz APRS", radio_assumed=False,
                       detail=comment.strip()[:48] or None, seen=int(now), heard_by=heard_by)
    return list(st.values())

NWR = [  # call, site, MHz, watts, lat, lon (FCC antenna locations as listed by radiostation.info, 2026-12-17)
    ("KWO37", "Los Angeles (Mt. Lukens)", 162.550, 300, 34.2254645, -118.0653289),
    ("WNG584", "Avalon (Catalina)", 162.525, 100, 33.3500812, -118.3527839),
    ("WZ2505", "Sandberg", 162.400, 100, 34.7445042, -118.7277675),
    ("WNG659", "El Paso Mtns. (Ridgecrest)", 162.425, 300, 35.4774117, -117.7007067),
    ("KIH34", "Santa Barbara (Broadcast Peak)", 162.400, 330, 34.5253642, -119.9587458),
    ("KIH31", "San Luis Obispo", 162.550, 330, 35.3604305, -120.6558895),
    ("WWG21", "Santa Ana", 162.450, 100, 33.8176362, -117.6359636),
    ("KEC62", "San Diego (Mt. Woodson)", 162.400, 100, 33.0087512, -116.9709635),
    ("WNG637", "San Diego Marine (Mt. Soledad)", 162.425, 100, 32.8382657, -117.2498435),
    ("KIG78", "Coachella (Cactus City)", 162.400, 100, 33.6548878, -115.9878695),
    ("WXM66", "Victorville", 162.500, 100, 34.2321174, -117.2353032),
]

def nwr(now):
    return [dict(id=f"nw:{c}", net="nwr", infra=True, name=f"{c} {site}", kind="weather radio (broadcast)",
                 lat=la, lon=lo, radio=f"{f:.3f} MHz, {w} W", radio_assumed=False, detail="NOAA Weather Radio",
                 seen=int(now)) for c, site, f, w, la, lo in NWR]


# ---------------- pathways ----------------
RANGE_KM = {  # plausible single-hop reach by (a infra, b infra); conservative, terrain ignored
    ("meshtastic", True, True): 40, ("meshtastic", True, False): 15, ("meshtastic", False, False): 4,
    ("meshcore", True, True): 40, ("meshcore", True, False): 15, ("meshcore", False, False): 4,
    ("aprs", True, True): 80,
}

def links(nodes, now):
    out, by = [], {}
    for n in nodes:
        by.setdefault((n["net"], n["radio"]), []).append(n)
    for (net, radio), grp in by.items():
        if net == "nwr":
            continue
        for i, a in enumerate(grp):
            for b in grp[i + 1:]:
                ia, ib = a["infra"], b["infra"]
                r = RANGE_KM.get((net, True, True) if ia and ib else (net, True, False) if ia or ib else (net, False, False))
                if r is None:
                    continue
                d = km((a["lat"], a["lon"]), (b["lat"], b["lon"]))
                if d <= r:
                    out.append(dict(a=a["id"], b=b["id"], km=round(d, 1), kind="inferred", evidence_grade=("D" if not (a["radio_assumed"] or b["radio_assumed"]) else "E"), last_seen_ms=int(min(a["seen"], b["seen"])*1000)))
    ids = {n["id"] for n in nodes}
    for n in nodes:
        hb = n.get("heard_by")
        if hb and f"ap:{hb}" in ids and f"ap:{hb}" != n["id"]:
            a, b = n["id"], f"ap:{hb}"
            out = [l for l in out if {l["a"], l["b"]} != {a, b}]
            na = next(x for x in nodes if x["id"] == b)
            out.append(dict(a=a, b=b, km=round(km((n["lat"], n["lon"]), (na["lat"], na["lon"])), 1), kind="observed", evidence_grade="B", last_seen_ms=int(now*1000)))
    return prune(out)


def prune(edges, k=5):
    """Keep every observed link plus each node's k nearest inferred links."""
    from collections import defaultdict
    nb = defaultdict(list)
    for l in edges:
        nb[l["a"]].append(l); nb[l["b"]].append(l)
    keep = {}
    for ls in nb.values():
        obs = [l for l in ls if l["kind"] == "observed"]
        for l in obs + sorted((l for l in ls if l["kind"] != "observed"), key=lambda x: x["km"])[:k]:
            keep[(l["a"], l["b"])] = l
    return list(keep.values())


def main(argv):
    now = time.time()
    mt = meshtastic(get_json("https://meshmap.net/nodes.json"), now)
    mc = meshcore(get_json("https://map.meshcore.io/api/v1/nodes"), now)
    ap = aprs(aprs_listen(int(argv[1]) if len(argv) > 1 else 90), now)
    nodes = mt + mc + ap + nwr(now)
    for n in nodes:
        n["third_party"] = True
    edges = links(nodes, now)
    doc = dict(schema="bluebox.socal/1", built=datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds"),
               bbox=BBOX, max_age_days=MAX_AGE_DAYS, nodes=nodes, links=edges,
               sources={"meshtastic": "meshmap.net", "meshcore": "map.meshcore.io", "aprs": "APRS-IS (read-only)",
                        "nwr": "NOAA Weather Radio / FCC antenna sites"})
    root = pathlib.Path(__file__).resolve().parent
    out = pathlib.Path(argv[0]) if argv else root / "data" / "socal.json"
    seconds = int(argv[1]) if len(argv) > 1 else 90
    if len(argv) > 1:
        # argv[1] controls the bounded APRS-IS receive-only listen.
        ap = aprs(aprs_listen(seconds), now)
        nodes = mt + mc + ap + nwr(now)
        for n in nodes: n["third_party"] = True
        edges = links(nodes, now)
        doc.update(nodes=nodes, links=edges)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(doc, separators=(",", ":")))
    template = (root / "offline-map-template.html").read_text()
    core = (root / "topology-core.js").read_text()
    core = core.replace("export const ", "const ").replace("export function ", "function ")
    core += "\\nwindow.LWebTopology={buildTopology,findPath,edgeState,evidenceGrade,renderOpacity};\\n"
    page = template.replace("/*TOPOLOGY_DATA*/{}", json.dumps(doc, separators=(",", ":")).replace("</", "<\\/"))
    page = page.replace("/*TOPOLOGY_CORE*/", core)
    (root / "offline-map.html").write_text(page)
    print(len(nodes), "nodes", len(edges), "links; offline map bundled")

if __name__ == "__main__":
    main(sys.argv[1:])
