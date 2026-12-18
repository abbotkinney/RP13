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
        self.rp13_engine=rp13_engine;self.resource_engine=resource_engine;self.nodes={};self.links={};self.observations={};self._event_sequence=0;self.revision=0;self.refresh_from_engine()
    def process_frame(self,frame:bytes,*,now_ms:int,peer_context=None,profile:str="rp13-v1"):
        result=self.rp13_engine.process_frame(frame,now_ms=now_ms,peer_context=peer_context,profile=profile);observation_id=None;outcome=getattr(result,"outcome",None);reason=getattr(getattr(outcome,"reason",None),"value",None)
        if getattr(result,"accepted",False) is True and outcome is not None and getattr(outcome,"applied",False) is True and reason=="APPLIED":
            self._event_sequence+=1;node_id=getattr(outcome,"node_id",None)
            if node_id is not None:
                observation_id=f"rp13-event:{self._event_sequence}";self.observations[observation_id]={"id":observation_id,"subject":f"rp13:{node_id}","kind":f"opcode-{outcome.opcode}","source":"rp13-engine","observed_at_ms":int(now_ms),"evidence":"observed","memory":"operational","detail":"Accepted and applied by UnifiedRP13Engine"}
            self.refresh_from_engine()
            if node_id is not None and f"rp13:{node_id}" in self.nodes:self.nodes[f"rp13:{node_id}"]["last_seen_ms"]=int(now_ms)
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

    def snapshot(self):
        return {"schema_version":1,"revision":self.revision,"nodes":[self.nodes[k] for k in sorted(self.nodes)],"links":[self.links[k] for k in sorted(self.links)],"observations":[self.observations[k] for k in sorted(self.observations)],"mnp":{"enabled":False,"deferred_to":"Version 3"}}
