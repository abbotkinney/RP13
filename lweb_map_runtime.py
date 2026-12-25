"""Host-side bridge from UnifiedRP13Engine to the LWeb Map model; no raw-frame parsing."""
from __future__ import annotations
from dataclasses import dataclass
from typing import Any
@dataclass(frozen=True)
class MapRuntimeResult:
    engine_result: Any
    map_revision: int
    observation_id: str | None
class LWebMapRuntime:
    def __init__(self,rp13_engine:Any,resource_engine:Any|None=None):
        if rp13_engine is None or not callable(getattr(rp13_engine,"process_frame",None)):raise TypeError("a UnifiedRP13Engine-compatible runtime is required")
        self.rp13_engine=rp13_engine;self.resource_engine=resource_engine;self.nodes={};self.links={};self.observations={};self._event_sequence=0;self.revision=0;self.mnp_status={"enabled":True,"version":"lweb.mnp/1","mode":"semantic-adapter","accepted":False,"counts":{"nodes":0,"links":0,"observations":0,"rejected":0},"diagnostics":[]};self._bluebox_scout=None;self._bluebox_exchange=None;self.refresh_from_engine()
    def process_frame(self,frame:bytes,*,now_ms:int,peer_context=None,profile:str="rp13-v1",transport:str|None=None,endpoint=None,via:int=0):
        if transport is not None:
            if endpoint is None:raise ValueError("transport endpoint is required for peer binding")
            from lweb.bluebox_adapters import ScoutIngress, ExchangeEvidence
            if self._bluebox_scout is None:self._bluebox_scout=ScoutIngress(self.rp13_engine)
            if self._bluebox_exchange is None:self._bluebox_exchange=ExchangeEvidence()
            result=self._bluebox_scout.ingest(frame,transport=transport,endpoint=endpoint if endpoint is not None else via,now_ms=now_ms,profile=profile)
        else:
            result=self.rp13_engine.process_frame(frame,now_ms=now_ms,peer_context=peer_context,profile=profile)
        observation_id=None;outcome=getattr(result,"outcome",None);reason=getattr(getattr(outcome,"reason",None),"value",None)
        if getattr(result,"accepted",False) is True and outcome is not None and getattr(outcome,"applied",False) is True and reason=="APPLIED":
            self._event_sequence+=1;node_id=getattr(outcome,"node_id",None)
            if node_id is not None:
                observation_id=f"rp13-event:{self._event_sequence}";self.observations[observation_id]={"id":observation_id,"subject":f"rp13:{node_id}","kind":f"opcode-{outcome.opcode}","source":"rp13-engine","observed_at_ms":int(now_ms),"evidence":"observed","memory":"operational","detail":"Accepted and applied by UnifiedRP13Engine"}
            self.refresh_from_engine()
            if node_id is not None and f"rp13:{node_id}" in self.nodes:self.nodes[f"rp13:{node_id}"]["last_seen_ms"]=int(now_ms)
        if transport is not None and result is not None:
            if self._bluebox_exchange.observe(result,frame=frame,transport=transport,via=via,now_ms=now_ms):
                self.import_bluebox_exchange(self._bluebox_exchange)
        return MapRuntimeResult(result,self.revision,observation_id)
    def refresh_from_engine(self):
        state=self.rp13_engine.snapshot();next_nodes={};gps={int(r["node_id"]):r for r in state.get("gps",[])};peers={int(r["node_id"]):r for r in state.get("peer_table",[])};framebuffers={int(r["node_id"]):r for r in state.get("framebuffer",[])};peer_state=getattr(getattr(self.rp13_engine,"state",None),"peers",{})
        for node_id in sorted(set(peers)|set(gps)):
            p=gps.get(node_id);peer=peers.get(node_id,{});key=f"rp13:{node_id}"
            next_nodes[key]={"id":key,"label":f"RP13 node {node_id}","kind":"rp13-node","source":"rp13-engine","source_record_id":str(node_id),"lat":p["lat_e7"]/1e7 if p else None,"lon":p["lon_e7"]/1e7 if p else None,"state_id":p.get("state_id") if p else None,"evidence":"observed","memory":"operational","trust":"engine-admitted","availability":"locally-observed","authorization":"not-authorized","capabilities_mask":getattr(peer_state.get(node_id),"caps_mask",0),"framebuffer":({"width":80,"height":60,"bits_per_pixel":1,"hex":framebuffers[node_id]["hex"]} if node_id in framebuffers else None),"last_seen_ms":peer.get("last_seen_ms")}
        stale={k for k,v in self.nodes.items() if v.get("source")=="rp13-engine" and k not in next_nodes}
        for key in stale: del self.nodes[key]
        for key,value in next_nodes.items():
            prior=self.nodes.get(key,{})
            if prior.get("last_seen_ms") is not None and value.get("last_seen_ms") is None:
                value["last_seen_ms"]=prior["last_seen_ms"]
            self.nodes[key]=value
        self.revision+=1;return self.snapshot()
    def import_cmom(self,bundle):
        if not isinstance(bundle,dict):raise TypeError("CMOM bundle must be a mapping")
        for r in bundle.get("nodes",[]):
            sid=r.get("id",r.get("node_id"))
            if sid is None:continue
            key=f"cmom:{sid}";lat=r.get("latitude",r.get("lat"));lon=r.get("longitude",r.get("lon"))
            if (lat is None)!=(lon is None) or (lat is not None and (not -90<=lat<=90 or not -180<=lon<=180)):lat=lon=None
            self.nodes[key]={"id":key,"label":r.get("label",r.get("name",str(sid))),"kind":r.get("kind","cmom-entity"),"source":"cmom","source_record_id":str(sid),"lat":lat,"lon":lon,"evidence":r.get("evidence","declared"),"memory":r.get("memory","operational"),"trust":r.get("verification","unknown"),"authorization":"not-authorized"}
        ids={r["id"] for r in self.nodes.values() if r["source"]=="cmom"}
        for r in bundle.get("links",[]):
            src,dst=r.get("from",r.get("source_id")),r.get("to",r.get("target_id"))
            if src is None or dst is None:continue
            a,b=f"cmom:{src}",f"cmom:{dst}"
            if a in ids and b in ids and a!=b:
                key=f"cmom-link:{r.get('id',str(src)+':'+str(dst))}";self.links[key]={"id":key,"from":a,"to":b,"kind":r.get("kind",r.get("relationship","cmom-relationship")),"source":"cmom","evidence":r.get("evidence","declared"),"authorization":"not-authorized"}
        self.revision+=1;return self.snapshot()
    def import_rlink(self,bundle):
        if not isinstance(bundle,dict):raise TypeError("R-LINK bundle must be a mapping")
        ids=set()
        for r in bundle.get("nodes",[]):
            sid=r.get("id")
            if sid is None:continue
            key=f"rlink:{sid}";ids.add(key);lat=r.get("lat");lon=r.get("lon")
            if (lat is None)!=(lon is None) or (lat is not None and (not -90<=lat<=90 or not -180<=lon<=180)):lat=lon=None
            self.nodes[key]={"id":key,"label":r.get("label",str(sid)),"kind":"rlink-endpoint","source":"rlink","source_record_id":str(sid),"lat":lat,"lon":lon,"evidence":r.get("evidence","observed"),"trust":r.get("identity_status","unknown"),"availability":r.get("availability","discovered-only"),"membership":r.get("lweb_membership","unknown"),"delivery_mode":r.get("delivery_mode","unknown"),"transports":list(r.get("transports") or []),"last_round_trip_ms":r.get("last_round_trip_ms"),"round_trip_ms":r.get("round_trip_ms"),"capacity":r.get("capacity"),"reliability":r.get("reliability"),"provenance":r.get("provenance","rlink-normalized-record"),"authorization":"not-authorized"}
        for r in bundle.get("links",[]):
            a,b=f"rlink:{r.get('from')}",f"rlink:{r.get('to')}"
            if a in ids and b in ids and a!=b:
                key=f"rlink-link:{r.get('id',a+':'+b)}";self.links[key]={"id":key,"from":a,"to":b,"kind":r.get("kind","route-link"),"source":"rlink","evidence":r.get("evidence","observed"),"state":r.get("state","discovered"),"transport":r.get("transport","unknown"),"delivery_mode":r.get("delivery_mode","unknown"),"last_round_trip_ms":r.get("last_round_trip_ms"),"round_trip_ms":r.get("round_trip_ms"),"capacity":r.get("capacity"),"reliability":r.get("reliability"),"provenance":r.get("provenance","rlink-normalized-record"),"authorization":"not-authorized"}
        self.revision+=1;return self.snapshot()
    def import_mnp(self, bundle, *, now_ms: int | None = None):
        """Import versioned MNP semantic records into the shared topology.

        This is a semantic adapter, not an RP13 frame decoder. Bad records are
        skipped with bounded diagnostics; valid records in the same bundle land.
        Imported membership/reachability is descriptive only and never grants
        authorization or relay permission.
        """
        import math
        now_ms = int(now_ms if now_ms is not None else __import__("time").time() * 1000)
        diagnostics = []
        nodes_added = links_added = observations_added = 0
        def warn(kind, index, reason):
            if len(diagnostics) < 200:
                diagnostics.append({"kind": kind, "index": index, "reason": reason})
        def record_id(value):
            if isinstance(value, bool) or value is None:
                return None
            if isinstance(value, int):
                value = str(value)
            if not isinstance(value, str) or not value.strip() or len(value.strip()) > 128:
                return None
            value = value.strip()
            if any(ord(ch) < 32 or ord(ch) == 127 for ch in value):
                return None
            return value
        def finite(value):
            if isinstance(value, bool) or not isinstance(value, (int, float)):
                return None
            value = float(value)
            return value if math.isfinite(value) else None
        def enum(value, allowed, fallback):
            return value if isinstance(value, str) and value in allowed else fallback
        def ms(value):
            value = finite(value)
            return int(value) if value is not None and 0 <= value <= now_ms + 300000 else None
        if not isinstance(bundle, dict):
            warn("bundle", -1, "bundle-must-be-object")
            self.mnp_status = {"enabled": True, "version": "lweb.mnp/1", "mode": "semantic-adapter",
                               "accepted": False, "counts": {"nodes": 0, "links": 0, "observations": 0, "rejected": 1},
                               "diagnostics": diagnostics}
            return self.snapshot()
        if bundle.get("schema") != "lweb.mnp/1" or bundle.get("version") != 1:
            warn("bundle", -1, "unsupported-schema-or-version")
            self.mnp_status = {"enabled": True, "version": "lweb.mnp/1", "mode": "semantic-adapter",
                               "accepted": False, "counts": {"nodes": 0, "links": 0, "observations": 0, "rejected": 1},
                               "diagnostics": diagnostics}
            return self.snapshot()
        node_records = bundle.get("nodes") if isinstance(bundle.get("nodes"), list) else []
        link_records = bundle.get("links") if isinstance(bundle.get("links"), list) else []
        observation_records = bundle.get("observations") if isinstance(bundle.get("observations"), list) else []
        if len(node_records) > 10000: warn("nodes", -1, "node-limit-truncated")
        if len(link_records) > 20000: warn("links", -1, "link-limit-truncated")
        if len(observation_records) > 20000: warn("observations", -1, "observation-limit-truncated")
        node_records, link_records, observation_records = node_records[:10000], link_records[:20000], observation_records[:20000]
        ids = set()
        memberships = {"unknown", "candidate", "member", "gateway"}
        delivery_modes = {"unknown", "realtime", "store-forward", "intermittent"}
        transports = {"rf", "wifi", "ethernet", "usb", "udp", "websocket", "internet", "unknown"}
        evidence_values = {"observed", "simulated", "predicted", "declared"}
        memories = {"operational", "encounter", "learned"}
        for i, raw in enumerate(node_records):
            if not isinstance(raw, dict):
                warn("node", i, "record-must-be-object"); continue
            sid = record_id(raw.get("id", raw.get("node_id")))
            if sid is None:
                warn("node", i, "invalid-id"); continue
            key = "mnp:" + sid
            if key in ids:
                warn("node", i, "duplicate-id"); continue
            lat, lon = finite(raw.get("latitude", raw.get("lat"))), finite(raw.get("longitude", raw.get("lon")))
            if (lat is None) != (lon is None) or (lat is not None and not (-90 <= lat <= 90 and -180 <= lon <= 180)):
                lat = lon = None
                warn("node", i, "invalid-coordinates-dropped")
            round_trip_at = ms(raw.get("last_round_trip_ms"))
            if raw.get("last_round_trip_ms") is not None and round_trip_at is None:
                warn("node", i, "invalid-or-future-round-trip-time-dropped")
            round_trip_ms = finite(raw.get("round_trip_ms"))
            self.nodes[key] = {
                "id": key, "label": str(raw.get("label") or raw.get("name") or sid)[:160],
                "kind": str(raw.get("kind") or "mnp-node")[:48], "source": "mnp",
                "source_record_id": sid, "lat": lat, "lon": lon,
                "evidence": enum(raw.get("evidence"), evidence_values, "declared"),
                "observed_at_ms": ms(raw.get("observed_at_ms")),
                "trust": "mnp-reported", "availability": "discovered-only",
                "membership": ("candidate" if isinstance(raw.get("membership"), str) and raw.get("membership") in {"member", "gateway"} else enum(raw.get("membership"), memberships, "unknown")),
                "delivery_mode": enum(raw.get("delivery_mode"), delivery_modes, "unknown"),
                "transports": [v for v in (raw.get("transports") or [])[:16] if isinstance(v, str) and v in transports] if isinstance(raw.get("transports") or [], list) else [],
                "last_round_trip_ms": None,
                "round_trip_ms": None,
                "capacity": raw.get("capacity") if isinstance(raw.get("capacity"), dict) else None,
                "reliability": finite(raw.get("reliability")),
                "provenance": str(raw.get("provenance") or "mnp")[:256],
                "authorization": "not-authorized",
                "metadata": {**(raw.get("metadata") if isinstance(raw.get("metadata"), dict) else {}),
                             **({"capabilities": raw["capabilities"]} if raw.get("capabilities") is not None else {}),
                             "reported_membership": raw.get("membership", "unknown"),
                             "reported_last_round_trip_ms": round_trip_at,
                             "reported_round_trip_ms": round_trip_ms},
            }
            ids.add(key); nodes_added += 1
        for i, raw in enumerate(link_records):
            if not isinstance(raw, dict):
                warn("link", i, "record-must-be-object"); continue
            src, dst = record_id(raw.get("from", raw.get("source_id"))), record_id(raw.get("to", raw.get("target_id")))
            if src is None or dst is None or src == dst or "mnp:" + src not in ids or "mnp:" + dst not in ids:
                warn("link", i, "invalid-or-unknown-endpoint"); continue
            observed_at, last_round_trip_at = ms(raw.get("observed_at_ms")), ms(raw.get("last_round_trip_ms"))
            round_trip_ms = finite(raw.get("round_trip_ms"))
            link_id = record_id(raw.get("id")) or f"{src}:{dst}:{i}"
            key = "mnp-link:" + link_id
            self.links[key] = {
                "id": key, "from": "mnp:" + src, "to": "mnp:" + dst,
                "directed": raw.get("directed") is not False,
                "kind": str(raw.get("kind") or "mnp-relationship")[:48], "source": "mnp",
                "evidence": "declared",
                "observed_at_ms": None, "last_seen_ms": None,
                "state": "discovered",
                "transport": enum(raw.get("transport"), transports, "unknown"),
                "delivery_mode": enum(raw.get("delivery_mode"), delivery_modes, "unknown"),
                "last_round_trip_ms": None,
                "round_trip_ms": None,
                "capacity": raw.get("capacity") if isinstance(raw.get("capacity"), dict) else None,
                "reliability": finite(raw.get("reliability")),
                "provenance": str(raw.get("provenance") or "mnp")[:256],
                "authorization": "not-authorized",
                "metadata": {**(raw.get("metadata") if isinstance(raw.get("metadata"), dict) else {}),
                            "reported_state": raw.get("state"),
                            "reported_evidence": enum(raw.get("evidence"), evidence_values, "declared"),
                            "reported_observed_at_ms": observed_at,
                            "reported_last_round_trip_ms": last_round_trip_at,
                            "reported_round_trip_ms": round_trip_ms},
            }
            links_added += 1
        for i, raw in enumerate(observation_records):
            if not isinstance(raw, dict):
                warn("observation", i, "record-must-be-object"); continue
            sid, oid, kind = record_id(raw.get("subject", raw.get("node_id"))), record_id(raw.get("id")), raw.get("kind")
            if sid is None or "mnp:" + sid not in ids or oid is None or not isinstance(kind, str) or not kind.strip():
                warn("observation", i, "invalid-or-unknown-subject"); continue
            key = "mnp-observation:" + oid
            self.observations[key] = {
                "id": key, "subject": "mnp:" + sid, "kind": kind.strip()[:64],
                "source": "mnp", "observed_at_ms": ms(raw.get("observed_at_ms")),
                "evidence": enum(raw.get("evidence"), evidence_values, "declared"),
                "memory": enum(raw.get("memory"), memories, "encounter"),
                "detail": str(raw.get("detail"))[:512] if raw.get("detail") is not None else None,
            }
            observations_added += 1
        if nodes_added or links_added or observations_added:
            self.revision += 1
        self.mnp_status = {
            "enabled": True, "version": "lweb.mnp/1", "mode": "semantic-adapter", "accepted": True,
            "counts": {"nodes": nodes_added, "links": links_added, "observations": observations_added, "rejected": len(diagnostics)},
            "diagnostics": diagnostics,
        }
        return self.snapshot()

    def project_resource_reverse_pointers(self):
        """Project latest Resource Engine dependency backlinks into shared topology."""
        if self.resource_engine is None:
            raise RuntimeError("LWeb Resource Engine is not attached")
        manifests = self.resource_engine.manifests
        latest = {
            rid: max(versions, key=lambda item: item.revision)
            for rid, versions in manifests.items() if versions
        }
        referenced = set(self.resource_engine.reverse_dependencies)
        for dependents in self.resource_engine.reverse_dependencies.values():
            referenced.update(dependents)
        changed = False
        for rid in sorted(referenced | set(latest)):
            manifest = latest.get(rid)
            key = f"resource:{rid}"
            prior = self.nodes.get(key, {})
            prior_metadata = prior.get("metadata", {}) if isinstance(prior, dict) else {}
            if manifest is None:
                unresolved = {
                    "id": key, "label": f"Unresolved resource {rid[:12]}",
                    "kind": "lweb-resource-reference", "source": "lweb-resource-engine",
                    "source_record_id": rid, "evidence": "declared",
                    "memory": "operational", "trust": "local-reference",
                    "availability": "dependency-not-present", "authorization": "not-authorized",
                    "metadata": {"rid": rid, "unresolved": True},
                }
                if self.nodes.get(key) != unresolved:
                    self.nodes[key] = unresolved
                    changed = True
                continue
            metadata = dict(prior_metadata) if isinstance(prior_metadata, dict) else {}
            metadata.update({
                "rid": manifest.rid, "cid": manifest.cid,
                "canonicalName": manifest.canonical_name,
                "revision": manifest.revision, "mediaType": manifest.media_type,
                "publisher": manifest.publisher,
                "dependencies": list(manifest.dependencies),
            })
            node = {
                **(prior if isinstance(prior, dict) else {}),
                "id": key, "label": manifest.canonical_name, "kind": "lweb-resource",
                "source": "lweb-resource-engine", "source_record_id": rid,
                "evidence": prior.get("evidence", "declared") if isinstance(prior, dict) else "declared",
                "memory": "operational",
                "trust": prior.get("trust", "manifest-present") if isinstance(prior, dict) else "manifest-present",
                "availability": prior.get("availability", "locally-published") if isinstance(prior, dict) else "locally-published",
                "authorization": "not-authorized", "metadata": metadata,
            }
            if self.nodes.get(key) != node:
                self.nodes[key] = node
                changed = True
        expected = set()
        for dependency_rid, dependent_rids in self.resource_engine.reverse_dependencies.items():
            source = f"resource:{dependency_rid}"
            for dependent_rid in sorted(dependent_rids):
                target = f"resource:{dependent_rid}"
                if source not in self.nodes or target not in self.nodes:
                    continue
                link_id = f"resource-reverse-pointer:{dependency_rid}:{dependent_rid}"
                expected.add(link_id)
                link = {
                    "id": link_id, "from": source, "to": target, "directed": True,
                    "kind": "resource-reverse-pointer", "source": "lweb-resource-engine",
                    "evidence": "declared", "state": "discovered",
                    "availability": "discovered-only", "authorization": "not-authorized",
                    "metadata": {
                        "dependencyRid": dependency_rid,
                        "dependentRid": dependent_rid,
                        "meaning": "referenced-resource-to-dependent-resource",
                    },
                }
                if self.links.get(link_id) != link:
                    self.links[link_id] = link
                    changed = True
        for link_id, link in list(self.links.items()):
            if (link.get("kind") == "resource-reverse-pointer"
                    and link.get("source") == "lweb-resource-engine"
                    and link_id not in expected):
                del self.links[link_id]
                changed = True
        if changed:
            self.revision += 1
        return self.snapshot()

    def export_mnp_resource_bundle(self):
        """Export resource identity and reverse-pointer relationships as lweb.mnp/1."""
        if self.resource_engine is None:
            raise RuntimeError("LWeb Resource Engine is not attached")
        self.project_resource_reverse_pointers()
        latest = {
            rid: max(versions, key=lambda item: item.revision)
            for rid, versions in self.resource_engine.manifests.items() if versions
        }
        all_rids = set(latest) | set(self.resource_engine.reverse_dependencies)
        for dependents in self.resource_engine.reverse_dependencies.values():
            all_rids.update(dependents)
        nodes = []
        for rid in sorted(all_rids):
            manifest = latest.get(rid)
            nodes.append({
                "id": rid,
                "label": manifest.canonical_name if manifest else f"Unresolved resource {rid[:12]}",
                "kind": "lweb-resource",
                "evidence": "declared",
                "metadata": {
                    "rid": rid,
                    "canonical_name": manifest.canonical_name if manifest else None,
                    "cid": manifest.cid if manifest else None,
                    "revision": manifest.revision if manifest else None,
                    "publisher": manifest.publisher if manifest else None,
                    "resource_pointer": True,
                    "unresolved": manifest is None,
                },
            })
        links = []
        for dependency_rid, dependent_rids in sorted(self.resource_engine.reverse_dependencies.items()):
            for dependent_rid in sorted(dependent_rids):
                links.append({
                    "id": f"{dependency_rid}{dependent_rid}",
                    "from": dependency_rid, "to": dependent_rid,
                    "directed": True, "kind": "resource-reverse-pointer",
                    "evidence": "declared",
                    "metadata": {
                        "dependency_rid": dependency_rid,
                        "dependent_rid": dependent_rid,
                        "meaning": "referenced-resource-to-dependent-resource",
                    },
                })
        return {"schema": "lweb.mnp/1", "version": 1,
                "nodes": nodes, "links": links, "observations": []}

    def resolve_mnp_resource_pointer(self, node_id: str, *, now_s: int, policy=None):
        """Resolve an imported MNP resource pointer against the local Resource Engine.

        MNP metadata is only a locator hint. The local engine canonicalizes the name,
        recomputes the RID, and independently verifies manifest/content under policy.
        No remote fetch or authority grant occurs here.
        """
        if self.resource_engine is None:
            raise RuntimeError("LWeb Resource Engine is not attached")
        node = self.nodes.get(node_id)
        if not isinstance(node, dict) or node.get("source") != "mnp":
            raise KeyError("MNP resource pointer was not imported")
        metadata = node.get("metadata")
        if not isinstance(metadata, dict) or metadata.get("resource_pointer") is not True:
            raise ValueError("MNP node is not a resource pointer")
        canonical_name = metadata.get("canonical_name")
        rid = metadata.get("rid")
        expected_cid = metadata.get("cid")
        expected_revision = metadata.get("revision")
        if not isinstance(canonical_name, str) or not isinstance(rid, str):
            raise ValueError("MNP resource pointer lacks canonical name or RID")
        if node_id != f"mnp:{rid}":
            raise ValueError("MNP node ID does not match its resource RID")
        if (not isinstance(expected_cid, str) or len(expected_cid) != 71
                or not expected_cid.startswith("sha256:")
                or any(ch not in "0123456789abcdef" for ch in expected_cid[7:])):
            raise ValueError("MNP resource pointer has an invalid content CID")
        if (not isinstance(expected_revision, int) or isinstance(expected_revision, bool)
                or expected_revision < 1):
            raise ValueError("MNP resource pointer has an invalid revision")
        canonical = self.resource_engine.canonicalize(canonical_name)
        if self.resource_engine.rid_for(canonical) != rid:
            raise ValueError("MNP resource pointer RID does not match its canonical name")
        result = self.resource_engine.resolve(canonical, now_s=now_s, policy=policy)
        if result.cid is not None and result.cid != expected_cid:
            raise ValueError("MNP resource pointer CID does not match local resource")
        if result.revision is not None and result.revision != expected_revision:
            raise ValueError("MNP resource pointer revision does not match local resource")
        return result

    def resolve_resource(self,engine_result,*,now_s:int,policy=None):
        """Resolve through Resource Engine and splice its resource record into topology."""
        if self.resource_engine is None:raise RuntimeError("LWeb Resource Engine is not attached")
        result=self.resource_engine.resolve_rp13_event(engine_result,now_s=now_s,policy=policy)
        outcome=getattr(engine_result,"outcome",None)
        admitted=(getattr(engine_result,"accepted",False) is True and outcome is not None and getattr(outcome,"applied",False) is True and getattr(getattr(outcome,"reason",None),"value",None)=="APPLIED")
        if not admitted:return result
        status=getattr(getattr(result,"status",None),"value",str(getattr(result,"status","unknown")))
        subject=f"rp13:{outcome.node_id}" if getattr(outcome,"node_id",None) is not None else None
        observation_id=f"resource-resolution:{self._event_sequence}:{status}"
        if status in {"FOUND_LOCAL_CURRENT","FOUND_LOCAL_STALE","FOUND_PEER_VERIFIED","FOUND_GATEWAY_VERIFIED"} and result.rid:
            resource_id=f"resource:{result.rid}"
            self.nodes[resource_id]={"id":resource_id,"label":result.canonical_name or result.rid,"kind":"lweb-resource","source":"lweb-resource-engine","source_record_id":result.rid,"evidence":"resolved","memory":"operational","trust":result.verification,"availability":status.lower().replace("_","-"),"authorization":"not-authorized","metadata":{"rid":result.rid,"cid":result.cid,"revision":result.revision,"mediaType":result.media_type,"schemaId":result.schema_id,"schemaVersion":result.schema_version,"publisher":result.publisher,"freshness":result.freshness,"verification":result.verification,"provenance":result.provenance,"resolveStatus":status}}
            if subject is not None and subject in self.nodes:
                link_id=f"rp13-resource:{outcome.node_id}:{outcome.page_id}:{outcome.slot_id}:{result.rid}"
                self.links[link_id]={"id":link_id,"from":subject,"to":resource_id,"kind":"rp13-resource-binding","source":"lweb-resource-engine","evidence":"resolved","authorization":"not-authorized","metadata":{"pageId":outcome.page_id,"slotId":outcome.slot_id,"resolveStatus":status}}
        if status in {"FOUND_LOCAL_CURRENT","FOUND_LOCAL_STALE","FOUND_PEER_VERIFIED","FOUND_GATEWAY_VERIFIED"}:
            self.project_resource_reverse_pointers()
        if subject is not None:
            self.observations[observation_id]={"id":observation_id,"subject":subject,"kind":"resource-resolution","source":"lweb-resource-engine","observed_at_ms":int(now_s)*1000,"evidence":"observed","memory":"operational","detail":f"{status}: {result.detail or result.canonical_name or 'resource resolution attempted'}"}
        self.revision+=1
        return result
    def record_fax_transfer(self, transfer: dict, *, observed_at_ms: int):
        """Project fax custody and resource state into the topology graph."""
        required = ("transfer_id", "origin_id", "destination_id", "baseline_cid",
                    "result_cid", "rows", "state", "transport")
        if any(key not in transfer for key in required):
            raise ValueError("fax transfer projection is missing required fields")
        transfer_id = str(transfer["transfer_id"])
        if not transfer_id or len(transfer_id) > 64:
            raise ValueError("invalid fax transfer ID")
        origin, destination = int(transfer["origin_id"]), int(transfer["destination_id"])
        if not 1 <= origin <= 0xFFFE or not 1 <= destination <= 0xFFFE:
            raise ValueError("fax endpoint IDs must be valid RP13 node IDs")
        if transfer["state"] not in ("QUEUED", "TRANSMITTED", "RECONSTRUCTED", "VERIFIED"):
            raise ValueError("invalid fax custody state")
        if not 0 <= int(transfer["rows"]) <= 60:
            raise ValueError("fax row count must be in 0..60")
        a, b = f"rp13:{origin}", f"rp13:{destination}"
        for peer, key in ((origin, a), (destination, b)):
            if key not in self.nodes:
                self.nodes[key] = {
                    "id": key, "label": f"RP13 node {peer}", "kind": "rp13-node",
                    "source": "lweb-fax-resource", "source_record_id": str(peer),
                    "lat": None, "lon": None, "evidence": "authenticated-session",
                    "memory": "operational", "trust": "session-admitted",
                    "availability": "observed", "authorization": "not-authorized",
                }
        fax = f"fax:{transfer_id}"
        self.nodes[fax] = {
            "id": fax, "label": f"Digital fax {transfer_id[:12]}",
            "kind": "lweb-fax-transfer", "source": "lweb-fax",
            "source_record_id": transfer_id, "evidence": "resource-record",
            "memory": "operational",
            "trust": "receipt-verified" if transfer["state"] == "VERIFIED" else "not-yet-verified",
            "availability": transfer["state"].lower(), "authorization": "not-authorized",
            "metadata": {
                "baselineCid": transfer["baseline_cid"], "resultCid": transfer["result_cid"],
                "rowsReceived": int(transfer["rows"]), "state": transfer["state"],
                "transport": transfer["transport"],
            },
        }
        for key, source, target, role in (
            (f"fax-origin:{transfer_id}", a, fax, "origin"),
            (f"fax-destination:{transfer_id}", fax, b, "destination"),
        ):
            self.links[key] = {
                "id": key, "from": source, "to": target, "kind": "fax-resource-transfer",
                "source": "lweb-fax", "evidence": "observed",
                "state": transfer["state"].lower(), "transport": transfer["transport"],
                "authorization": "not-authorized",
                "metadata": {"transferId": transfer_id, "role": role},
            }
        self._event_sequence += 1
        oid = f"fax-transfer:{self._event_sequence}:{transfer['state'].lower()}"
        self.observations[oid] = {
            "id": oid, "subject": fax, "kind": "fax-custody-transition",
            "source": "lweb-fax", "observed_at_ms": int(observed_at_ms),
            "evidence": "observed", "memory": "operational",
            "detail": f"{transfer['state']} · {transfer['rows']}/60 rows · {transfer['transport']}",
        }
        self.revision += 1
        return self.snapshot()

    def import_bluebox_exchange(self, exchange, *, host_id: int = 0):
        """Project Exchange evidence into shared topology; never authorize or route."""
        data = exchange.snapshot() if callable(getattr(exchange, "snapshot", None)) else exchange
        if not isinstance(data, dict) or not isinstance(data.get("nodes"), list) or not isinstance(data.get("directed_links"), list):
            raise TypeError("BlueBox Exchange snapshot is malformed")
        if len(data["nodes"]) > 10000 or len(data["directed_links"]) > 20000:
            raise ValueError("BlueBox Exchange snapshot exceeds bounds")
        for record in data["nodes"]:
            if not isinstance(record, dict): continue
            try: node_id = int(record["node_id"])
            except (KeyError, TypeError, ValueError): continue
            if not 1 <= node_id <= 0xFFFE: continue
            key = f"rp13:{node_id}"
            if key not in self.nodes:
                self.nodes[key] = {"id":key,"label":f"RP13 node {node_id}","kind":"rp13-node",
                    "source":"bluebox-exchange","source_record_id":str(node_id),"lat":None,"lon":None,
                    "evidence":"engine-admitted","memory":"operational","trust":"engine-admitted",
                    "availability":"locally-observed","authorization":"not-authorized"}
            self.nodes[key].setdefault("metadata", {}).update({
                "blueboxCapabilities":int(record.get("capabilities",0)),
                "blueboxTransports":list(record.get("transports") or []),
                "blueboxLastSeenMs":record.get("last_seen_ms")})
        for record in data["directed_links"]:
            if not isinstance(record, dict): continue
            try: source_id,target_id=int(record["from"]),int(record["to"])
            except (KeyError,TypeError,ValueError): continue
            if not (1 <= target_id <= 0xFFFE and (source_id == host_id or 1 <= source_id <= 0xFFFE)): continue
            source = "lweb:host" if source_id == host_id else f"rp13:{source_id}"
            target = f"rp13:{target_id}"
            if source_id == host_id and source not in self.nodes:
                self.nodes[source]={"id":source,"label":"LWeb host","kind":"lweb-host",
                    "source":"bluebox-exchange","evidence":"local-transport","memory":"operational",
                    "trust":"local","authorization":"not-authorized"}
            if source not in self.nodes or target not in self.nodes: continue
            transport=str(record.get("transport") or "unknown")[:32]
            link_id=f"bluebox-heard:{source_id}:{target_id}:{transport}"
            self.links[link_id]={"id":link_id,"from":source,"to":target,
                "kind":"bluebox-one-way-heard","source":"bluebox-exchange","directed":True,
                "evidence":"observed","state":"discovered","transport":transport,
                "authorization":"not-authorized","metadata":{
                    "heard":max(0,int(record.get("heard",0))),
                    "deliveryReceipts":max(0,int(record.get("delivery_receipts",0))),
                    "lastHeardMs":record.get("last_heard_ms"),
                    "lastReceiptMs":record.get("last_receipt_ms")}}
        self.revision += 1
        return self.snapshot()

    def record_sigil_hyperlink(self, *, local_node_id: int, peer_node_id: int,
                               parent_sigil: int, child_sigil: int, edge_token: int,
                               table_hash: str, session_id: str, role: str,
                               round_trip_ms: int, observed_at_ms: int):
        """Record a completed BLE parent/child round trip in the authoritative map."""
        import re
        def uint(value, maximum, label):
            if isinstance(value, bool) or not isinstance(value, int) or not 0 <= value <= maximum:
                raise ValueError(label + " is out of range")
            return value
        local_node_id = uint(local_node_id, 65534, "local_node_id")
        peer_node_id = uint(peer_node_id, 65534, "peer_node_id")
        if local_node_id == 0 or peer_node_id == 0 or local_node_id == peer_node_id:
            raise ValueError("distinct nonzero node IDs are required")
        parent_sigil = uint(parent_sigil, 31, "parent_sigil")
        child_sigil = uint(child_sigil, 31, "child_sigil")
        edge_token = uint(edge_token, 31, "edge_token")
        if parent_sigil == child_sigil or edge_token != (parent_sigil ^ child_sigil):
            raise ValueError("five-bit reverse pointer mismatch")
        if role not in ("parent", "child"):
            raise ValueError("role must be parent or child")
        parent_id, child_id = sorted((local_node_id, peer_node_id))
        if (role == "parent" and local_node_id != parent_id) or (role == "child" and local_node_id != child_id):
            raise ValueError("parent/child role does not match node ordering")
        def sigil5(node_id):
            return (node_id ^ (node_id >> 5) ^ (node_id >> 10)) & 31
        if parent_sigil != sigil5(parent_id) or child_sigil != sigil5(child_id):
            raise ValueError("five-bit sigils do not match node IDs")
        if not isinstance(table_hash, str) or not re.fullmatch(r"[0-9a-f]{8}", table_hash):
            raise ValueError("table_hash must be eight lowercase hex digits")
        if not isinstance(session_id, str) or not re.fullmatch(r"[0-9a-f]{16}", session_id):
            raise ValueError("session_id must be 16 lowercase hex digits")
        round_trip_ms = uint(round_trip_ms, 600000, "round_trip_ms")
        observed_at_ms = uint(observed_at_ms, 9007199254740991, "observed_at_ms")
        expected_hash = getattr(self.rp13_engine, "anchor_hash", None)
        if expected_hash is not None and f"{int(expected_hash) & 0xffffffff:08x}" != table_hash:
            raise ValueError("sigil table hash does not match this node's RP13 table")
        self.refresh_from_engine()
        local_key, peer_key = f"local:{local_node_id}", f"rp13:{peer_node_id}"
        if local_key not in self.nodes or peer_key not in self.nodes:
            raise ValueError("both local and peer nodes must be present in the shared topology")
        link_id = f"sigil-phy:{local_node_id}:{peer_node_id}"
        self.links[link_id] = {
            "id": link_id, "from": local_key, "to": peer_key, "directed": False,
            "kind": "sigil-physical-hyperlink", "source": "sigil-phy",
            "evidence": "observed", "evidence_grade": "A",
            "state": "verified", "transport": "ble-gatt",
            "availability": "reachable-now", "last_seen_ms": observed_at_ms,
            "last_round_trip_ms": observed_at_ms, "round_trip_ms": round_trip_ms,
            "authorization": "not-authorized",
            "metadata": {
                "sigil": {"tableHash": table_hash, "parentSigil": parent_sigil,
                          "childSigil": child_sigil, "edgeToken": edge_token,
                          "bits": 5},
                "negotiation": {"state": "round-trip-observed", "sessionId": session_id,
                                "role": role, "bidirectional": True,
                                "authenticated": False},
            },
        }
        observation_id = f"sigil-phy-observation:{local_node_id}:{peer_node_id}:{session_id}"
        self.observations[observation_id] = {
            "id": observation_id, "subject": local_key,
            "kind": "sigil-physical-hyperlink-round-trip", "source": "ble-gatt",
            "observed_at_ms": observed_at_ms, "evidence": "observed",
            "memory": "operational",
            "detail": f"Five-bit parent/child PHY round trip with node {peer_node_id}; edge {edge_token}.",
        }
        self.revision += 1
        return self.snapshot()

    def snapshot(self):
        return {"schema_version":1,"revision":self.revision,"nodes":[self.nodes[k] for k in sorted(self.nodes)],"links":[self.links[k] for k in sorted(self.links)],"observations":[self.observations[k] for k in sorted(self.observations)],"mnp":self.mnp_status}
