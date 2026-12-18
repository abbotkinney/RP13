"""BlueBox capability adapters for the canonical RP13 runtime.

Uses the repository's rp13_codec and a caller-owned UnifiedRP13Engine. It
does not vendor or instantiate a second RP13 engine. Discovery, delivery
evidence, routing claims and authorization remain separate concepts.
"""
from __future__ import annotations
import base64, hashlib, math, random, struct
from collections import OrderedDict
from dataclasses import dataclass, field
import rp13_codec as codec

class ScoutIngress:
    """Transport-bound peer demultiplexing over the one shared engine.

    HELLO binding is a local routing hint, not identity proof: RP13 v1 is
    unauthenticated.
    """
    def __init__(self, engine, *, max_bindings=4096):
        if not callable(getattr(engine, "process_frame", None)):
            raise TypeError("UnifiedRP13Engine-compatible engine required")
        if not 1 <= max_bindings <= 65536: raise ValueError("max_bindings out of range")
        self.engine, self.max_bindings = engine, max_bindings
        self.bindings = OrderedDict()
        self.frames = self.accepted = self.rejected = 0
    def ingest(self, frame, *, transport, endpoint, now_ms, profile="rp13-v1"):
        raw = bytes(frame); self.frames += 1
        if len(raw) != codec.FRAME_SIZE or not isinstance(transport, str) or not transport or endpoint is None:
            self.rejected += 1; return None
        try: hash(endpoint)
        except TypeError:
            self.rejected += 1; return None
        decoded = codec.decode(raw, strict=False)
        if decoded is None: self.rejected += 1; return None
        key = (transport, endpoint); peer_id = self.bindings.get(key)
        if decoded["opcode"] == codec.OP_HELLO: peer_id = decoded["node_id"]
        result = self.engine.process_frame(raw, now_ms=int(now_ms),
            peer_context={"node_id": peer_id} if peer_id else None, profile=profile)
        if result.accepted:
            self.accepted += 1
            if decoded["opcode"] == codec.OP_HELLO:
                self.bindings[key] = peer_id; self.bindings.move_to_end(key)
                while len(self.bindings) > self.max_bindings: self.bindings.popitem(last=False)
        else: self.rejected += 1
        return result

@dataclass
class EvidenceNode:
    node_id:int; first_seen_ms:int; last_seen_ms:int
    capabilities:int=0; uptime_s:int=0; transports:set=field(default_factory=set)
@dataclass
class DirectedEvidence:
    source:int; target:int; transport:str
    heard:int=0; last_heard_ms:int=0; delivery_receipts:int=0; last_receipt_ms:int|None=None

class ExchangeEvidence:
    """Evidence from accepted/applied frames; directed links; no inferred loss."""
    def __init__(self, *, lease_ms=45000):
        if lease_ms <= 0: raise ValueError("lease_ms must be positive")
        self.lease_ms=int(lease_ms); self.nodes={}; self.links={}; self.reported_paths=[]; self.revision=0
    def observe(self, result, *, frame, transport, via, now_ms):
        outcome=getattr(result,"outcome",None)
        if not getattr(result,"accepted",False) or outcome is None or not getattr(outcome,"applied",False): return False
        nid=getattr(outcome,"node_id",None)
        if not isinstance(nid,int) or not 1<=nid<=0xFFFE: return False
        now_ms=int(now_ms); node=self.nodes.get(nid)
        if node is None: node=self.nodes[nid]=EvidenceNode(nid,now_ms,now_ms)
        node.last_seen_ms=now_ms; node.transports.add(str(transport))
        d=codec.decode(bytes(frame),strict=False) or {}
        if d.get("opcode")==codec.OP_HELLO:
            node.capabilities=d["caps_mask"]; node.uptime_s=d["uptime_s"]
        if isinstance(via,int) and 0<=via<=0xFFFE and via!=nid:
            key=(via,nid,str(transport)); link=self.links.setdefault(key,DirectedEvidence(via,nid,str(transport)))
            link.heard+=1; link.last_heard_ms=now_ms
        self.revision+=1; return True
    def confirm_delivery(self, source, target, transport, *, now_ms):
        link=self.links.get((int(source),int(target),str(transport)))
        if link is None: return False
        link.delivery_receipts+=1; link.last_receipt_ms=int(now_ms); self.revision+=1; return True
    def expire(self, now_ms):
        gone={n for n,v in self.nodes.items() if int(now_ms)-v.last_seen_ms>=self.lease_ms}
        for n in gone: del self.nodes[n]
        for k in list(self.links):
            if k[0] in gone or k[1] in gone or int(now_ms)-self.links[k].last_heard_ms>=self.lease_ms: del self.links[k]
        if gone: self.revision+=1
        return sorted(gone)
    def observe_path(self,path,*,now_ms):
        ids=list(path)
        if len(ids)<2 or len(ids)>10 or any(not isinstance(x,int) or isinstance(x,bool) or not 1<=x<=0xFFFE for x in ids):
            return False
        self.reported_paths.append({"path":ids,"reported_at_ms":int(now_ms),"evidence":"unverified-route-report"})
        self.reported_paths=self.reported_paths[-1024:]
        self.revision+=1
        return True
    def articulation_points(self):
        """Predicted cut vertices on the undirected projection of observed links."""
        adjacency={}
        for a,b,_transport in self.links:
            adjacency.setdefault(a,set()).add(b)
            adjacency.setdefault(b,set()).add(a)
        discovered={}; low={}; cuts=set(); clock=[0]
        def visit(node,parent):
            discovered[node]=low[node]=clock[0]; clock[0]+=1
            children=0
            for other in adjacency.get(node,()):
                if other not in discovered:
                    children+=1; visit(other,node); low[node]=min(low[node],low[other])
                    if parent is not None and low[other]>=discovered[node]: cuts.add(node)
                elif other!=parent:
                    low[node]=min(low[node],discovered[other])
            if parent is None and children>1: cuts.add(node)
        for node in adjacency:
            if node not in discovered: visit(node,None)
        return sorted(cuts)
    def score(self,node_id,now_ms):
        node=self.nodes[node_id]
        weights={codec.CAP_RELAY:10,codec.CAP_FAX:6,codec.CAP_TABLE:6,codec.CAP_WEB:4,codec.CAP_GPS:4}
        caps=sum(weight for bit,weight in weights.items() if node.capabilities&bit)
        age=max(0,int(now_ms)-node.last_seen_ms)
        freshness=25*max(0.0,1-age/self.lease_ms)
        adjacent={other for (a,b,_t) in self.links for other in ((b,) if a==node_id else ((a,) if b==node_id else ()))}
        transports={t for (a,b,t) in self.links if node_id in (a,b)}|node.transports
        link_score=min(15,5*len(adjacent))+min(10,5*max(0,len(transports)-1)+(5 if transports else 0))
        uptime=min(8,2*math.log2(1+node.uptime_s/60)) if node.uptime_s else 0
        return {"total":round(caps+freshness+link_score+uptime,1),"capabilities":caps,
                "freshness":round(freshness,1),"links":link_score,"uptime":round(uptime,1),
                "delivery_reliability":None}
    def role(self,node_id,now_ms):
        node=self.nodes[node_id]
        transports={t for (a,b,t) in self.links if node_id in (a,b)}|node.transports
        score=self.score(node_id,now_ms)["total"]
        neighbours={other for (a,b,_t) in self.links for other in ((b,) if a==node_id else ((a,) if b==node_id else ()))}
        if transports & {"udp","tcp","websocket","internet"} and transports & {"lora","ble","audio","serial"}: return "gateway"
        if node.capabilities&codec.CAP_RELAY and score>=55 and len(neighbours)>=2: return "relay-candidate"
        if node.capabilities&codec.CAP_FAX and node.capabilities&codec.CAP_TABLE: return "fax-capable"
        return "leaf"
    def snapshot(self):
        return {"revision":self.revision,
          "nodes":[{"node_id":n.node_id,"first_seen_ms":n.first_seen_ms,"last_seen_ms":n.last_seen_ms,
                    "capabilities":n.capabilities,"uptime_s":n.uptime_s,"transports":sorted(n.transports),
                    "authorization":"not-authorized"} for n in sorted(self.nodes.values(),key=lambda x:x.node_id)],
          "reported_paths":list(self.reported_paths),
          "directed_links":[{"from":l.source,"to":l.target,"transport":l.transport,"heard":l.heard,
             "last_heard_ms":l.last_heard_ms,"delivery_receipts":l.delivery_receipts,
             "last_receipt_ms":l.last_receipt_ms,"state":"observed-one-way" if not l.delivery_receipts else "receipt-confirmed"}
             for l in sorted(self.links.values(),key=lambda x:(x.source,x.target,x.transport))]}

ROUTE_MAGIC=b"BR"; ROUTE_VERSION=1
ROUTE_FLOOD,ROUTE_DIRECT,ROUTE_REPORT=0,1,2
ROUTE_MAX_PATH=8

@dataclass
class RouteEnvelope:
    kind:int; source:int; destination:int; message_id:int; hops_left:int
    path:list=field(default_factory=list); forward_path:list|None=None; frame:bytes=b""
    def pack(self):
        if self.kind not in (0,1,2): raise ValueError("invalid route kind")
        if not (1<=self.source<=0xFFFE and 1<=self.destination<=0xFFFE) or self.source==self.destination: raise ValueError("invalid endpoints")
        if not 1<=self.message_id<=0xFFFF or not 0<=self.hops_left<=255 or len(self.path)>8 or (self.kind!=ROUTE_REPORT and self.hops_left==0): raise ValueError("route bounds")
        if len(set(self.path))!=len(self.path) or any(not 1<=x<=0xFFFE or x in (self.source,self.destination) for x in self.path): raise ValueError("invalid path")
        out=b"BR"+struct.pack(">BBHHHBB",1,self.kind,self.source,self.destination,self.message_id,self.hops_left,len(self.path))
        out+=b"".join(struct.pack(">H",x) for x in self.path)
        if self.kind==ROUTE_REPORT:
            if self.frame: raise ValueError("report cannot carry data frame")
            if self.forward_path is None: out+=b"\xff"
            else:
                if len(self.forward_path)>8 or len(set(self.forward_path))!=len(self.forward_path) or any(not 1<=x<=0xFFFE or x in (self.source,self.destination) for x in self.forward_path): raise ValueError("invalid report path")
                out+=bytes([len(self.forward_path)])+b"".join(struct.pack(">H",x) for x in self.forward_path)
        else:
            if len(self.frame)!=13 or codec.decode(self.frame,strict=False) is None: raise ValueError("valid RP13 frame required")
            if self.forward_path is not None: raise ValueError("data envelope cannot carry report path")
            out+=bytes(self.frame)
        return out
    @classmethod
    def unpack(cls,raw):
        raw=bytes(raw)
        if len(raw)<12 or raw[:2]!=b"BR": raise ValueError("not a route envelope")
        ver,kind,src,dst,mid,hops,count=struct.unpack(">BBHHHBB",raw[2:12])
        if ver!=1 or kind not in (0,1,2) or count>8: raise ValueError("unsupported route header")
        if not(1<=src<=0xFFFE and 1<=dst<=0xFFFE and src!=dst and 1<=mid<=0xFFFF): raise ValueError("invalid route identity")
        at=12
        if len(raw)<at+2*count: raise ValueError("truncated path")
        path=[int.from_bytes(raw[at+2*i:at+2*i+2],"big") for i in range(count)]; at+=2*count
        if len(set(path))!=len(path) or any(not 1<=x<=0xFFFE or x in (src,dst) for x in path): raise ValueError("invalid path")
        if kind==ROUTE_REPORT:
            if len(raw)<at+1: raise ValueError("truncated report")
            n=raw[at]
            if n==255 and len(raw)==at+1: forward=None
            else:
                if n>8 or len(raw)!=at+1+2*n: raise ValueError("bad report path length")
                forward=[int.from_bytes(raw[at+1+2*i:at+3+2*i],"big") for i in range(n)]
                if len(set(forward))!=len(forward) or any(not 1<=x<=0xFFFE or x in (src,dst) for x in forward): raise ValueError("invalid report path")
            return cls(kind,src,dst,mid,hops,path,forward,b"")
        frame=raw[at:]
        if len(frame)!=13 or codec.decode(frame,strict=False) is None: raise ValueError("invalid RP13 frame")
        if hops==0: raise ValueError("data envelope has exhausted hop budget")
        return cls(kind,src,dst,mid,hops,path,None,frame)

class RouteForwarder:
    """Bounded relay deduplication and strict direct/flood forwarding."""
    def __init__(self,node_id,*,relay_enabled=False,seen_limit=8192):
        if not 1<=node_id<=0xFFFE or seen_limit<1: raise ValueError("invalid relay config")
        self.node_id=node_id; self.relay_enabled=bool(relay_enabled); self.seen_limit=seen_limit; self.seen=OrderedDict()
    def forward(self,env):
        if not self.relay_enabled or env.source==self.node_id or env.hops_left<=1: return None
        key=(env.kind,env.source,env.message_id)
        if key in self.seen: return None
        if env.kind==ROUTE_DIRECT:
            if not env.path or env.path[0]!=self.node_id: return None
            path=env.path[1:]
        elif env.kind==ROUTE_FLOOD:
            if self.node_id in env.path or len(env.path)>=8: return None
            path=env.path+[self.node_id]
        else: return None
        self.seen[key]=None
        while len(self.seen)>self.seen_limit: self.seen.popitem(last=False)
        return RouteEnvelope(env.kind,env.source,env.destination,env.message_id,env.hops_left-1,path,frame=env.frame)

BLE_MAGIC=b"BX"; BLE_TEST_COMPANY_ID=0xFFFF
FAX_ROWS,FAX_ROW_BYTES,FAX_BYTES=60,10,600

def crc16(data):
    crc=0xFFFF
    for byte in data:
        crc^=byte<<8
        for _ in range(8): crc=((crc<<1)^0x1021)&0xFFFF if crc&0x8000 else (crc<<1)&0xFFFF
    return crc

def build_ble_advert(frame,page,sequence,*,company_id):
    if len(frame)!=13 or codec.decode(frame,strict=False) is None: raise ValueError("valid RP13 frame required")
    if company_id==BLE_TEST_COMPANY_ID: raise ValueError("0xFFFF is test-only; use assigned company ID or service data")
    if not 0<=company_id<=0xFFFE or not 0<=page<=255 or not 0<=sequence<=255: raise ValueError("BLE field out of range")
    body=BLE_MAGIC+bytes((page,sequence))+frame; body+=struct.pack(">H",crc16(body))
    mfg=struct.pack("<H",company_id)+body
    out=bytes((2,1,6,len(mfg)+1,0xFF))+mfg
    if len(out)>31: raise ValueError("legacy advertisement too long")
    return out

def parse_ble_advert(advert,*,company_id):
    raw=bytes(advert); i=0
    while i<len(raw):
        size=raw[i]
        if size==0: break
        end=i+1+size
        if end>len(raw): return None
        data=raw[i+2:end]
        if raw[i+1]==0xFF and len(data)==21 and int.from_bytes(data[:2],"little")==company_id:
            body=data[2:]
            if body[:2]!=BLE_MAGIC or crc16(body[:-2])!=int.from_bytes(body[-2:],"big"): return None
            frame=body[4:17]
            if codec.decode(frame,strict=False) is None: return None
            return body[2],body[3],frame
        i=end
    return None

class BLEFaxHydrator:
    """Page assembly scoped to sender/page; all 60 unique rows plus HELLO required."""
    def __init__(self,*,max_pages=128):
        if not 1<=max_pages<=4096: raise ValueError("max_pages out of range")
        self.max_pages=max_pages; self.pages=OrderedDict(); self.completed=OrderedDict(); self.last_completed_frames=None
    def hear(self,advert,*,company_id,sender_hint=None):
        self.last_completed_frames=None
        parsed=parse_ble_advert(advert,company_id=company_id)
        if parsed is None: return None
        page,seq,frame=parsed; d=codec.decode(frame,strict=False)
        if d["opcode"]==codec.OP_HELLO:
            sender=d["node_id"]
            generation=d["uptime_s"]
            key=(sender,page,generation)
            # A repeated HELLO starts a fresh carousel cycle. Discard stale
            # incomplete generations for this sender/page before accepting rows.
            for prior_key in list(self.pages):
                if prior_key[:2]==(sender,page) and prior_key!=key: self.pages.pop(prior_key,None)
            self.completed.pop(key,None)
        else:
            if isinstance(sender_hint,int) and 1<=sender_hint<=0xFFFE:
                candidates=[k for k in self.pages if k[0]==sender_hint and k[1]==page]
            else:
                candidates=[k for k in self.pages if k[1]==page]
            if len(candidates)!=1: return None
            key=candidates[0]
        sender=key[0]
        if key in self.completed: return self.completed[key]
        slot=self.pages.setdefault(key,{"hello":None,"rows":{},"row_frames":{}})
        self.pages.move_to_end(key)
        if d["opcode"]==codec.OP_HELLO:
            if seq!=0: return None
            if slot["hello"] is not None and slot["hello"]!=frame: self.pages.pop(key,None); return None
            slot["hello"]=frame
        elif d["opcode"]==codec.OP_FAX_DELTA:
            row=d["row_y"]
            if not 0<=row<60 or seq!=row+1: return None
            old=slot["rows"].get(row)
            if old is not None and old!=d["xor_mask"]: self.pages.pop(key,None); return None
            slot["rows"][row]=d["xor_mask"]
            slot["row_frames"][row]=frame
        else: return None
        while len(self.pages)>self.max_pages: self.pages.popitem(last=False)
        if slot["hello"] is None or len(slot["rows"])!=60: return None
        image=b"".join(slot["rows"][r] for r in range(60))
        self.last_completed_frames=(sender,page,(slot["hello"],)+tuple(slot["row_frames"][r] for r in range(60)))
        self.completed[key]=image; self.pages.pop(key,None)
        while len(self.completed)>self.max_pages: self.completed.popitem(last=False)
        return image
    def hear_into_runtime(self,advert,*,company_id,runtime,now_ms,endpoint,via=0):
        """Hydrate a full BLE snapshot through the same LWeb/RP13 runtime."""
        image=self.hear(advert,company_id=company_id)
        if image is None or self.last_completed_frames is None: return None
        sender,page,frames=self.last_completed_frames
        engine=getattr(runtime,"rp13_engine",None)
        reset=getattr(engine,"install_fax_baseline",None)
        if not callable(reset): raise TypeError("runtime engine cannot install fax baseline")
        reset(sender,bytes(FAX_BYTES))
        results=[]
        for frame in frames:
            results.append(runtime.process_frame(frame,now_ms=int(now_ms),transport="ble",
                                                 endpoint=endpoint,via=via))
        return {"image":image,"sender_id":sender,"page":page,"results":results}

def framebuffer_hash(image):
    if len(image)!=600: raise ValueError("framebuffer must be 600 bytes")
    return hashlib.sha256(image).hexdigest()

@dataclass
class FaxPlan:
    kind:str; frames:tuple; reason:str

class FaxSwitchboard:
    """Sparse XOR only after receiver confirms the exact previous image hash."""
    def __init__(self,node_id,anchors,capabilities):
        if not 1<=node_id<=0xFFFE: raise ValueError("invalid node ID")
        self.node_id=node_id; self.anchors=bytes(anchors); self.capabilities=capabilities
        self.anchor_hash=codec.anchors_crc32(self.anchors); self.confirmed={}; self.sent={}; self.peer_sessions={}
    def confirm(self,peer_id,reported_hash):
        old=self.sent.get(peer_id); ok=old is not None and hashlib.sha256(old).hexdigest()==reported_hash
        if ok: self.confirmed[peer_id]=reported_hash
        else: self.confirmed.pop(peer_id,None); self.sent.pop(peer_id,None)
        return ok
    def bind_peer_transport(self,peer_id,*,table_hash,session_bound):
        """Record transport/session context; caller must not infer authentication."""
        self.peer_sessions[int(peer_id)]={"table_hash":int(table_hash)&0xFFFFFFFF,"session_bound":bool(session_bound)}
    def plan_position(self,peer_id,lat_e7,lon_e7,tick=0):
        if not -900000000<=lat_e7<=900000000 or not -1800000000<=lon_e7<=1800000000:
            raise ValueError("coordinates outside WGS84")
        key=codec.pack_keyframe(self.node_id,lat_e7,lon_e7,tick&0xFFFF)
        anchors=[]
        if len(self.anchors)%8: raise ValueError("anchor table must contain 8-byte records")
        for i in range(0,len(self.anchors),8):
            anchors.append((int.from_bytes(self.anchors[i:i+4],"big",signed=True),
                            int.from_bytes(self.anchors[i+4:i+8],"big",signed=True)))
        nearest=None
        for idx,(alat,alon) in enumerate(anchors):
            dx,dy=lon_e7-alon,lat_e7-alat
            if -32768<=dx<=32767 and -32768<=dy<=32767:
                dist=dx*dx+dy*dy
                if nearest is None or dist<nearest[0]: nearest=(dist,idx,dx,dy)
        peer=self.peer_sessions.get(int(peer_id),{})
        if nearest is not None and peer.get("session_bound") and peer.get("table_hash")==self.anchor_hash:
            _,idx,dx,dy=nearest
            ptr=codec.pack_table_ptr(idx,dx,dy,tick&0xFFFF)
            return FaxPlan("table-pointer",(ptr,),f"shared anchor table; anchor {idx}")
        why="no nearby shared anchor" if nearest is None else "peer session/table not bound identically"
        return FaxPlan("keyframe",(key,),why)
    def plan_image(self,peer_id,image):
        image=bytes(image)
        if len(image)!=600: raise ValueError("framebuffer must be 600 bytes")
        if not self.capabilities&codec.CAP_FAX: raise ValueError("FAX capability not advertised")
        old=self.sent.get(peer_id); old_hash=hashlib.sha256(old).hexdigest() if old is not None else None
        if old is None or self.confirmed.get(peer_id)!=old_hash:
            frames=(codec.pack_hello(self.node_id,self.capabilities,self.anchor_hash,0),)+tuple(codec.pack_fax_delta(r,image[r*10:(r+1)*10]) for r in range(60))
            self.sent[peer_id]=image; self.confirmed.pop(peer_id,None)
            return FaxPlan("snapshot",frames,"unconfirmed baseline; zero-baseline snapshot")
        changed=[r for r in range(60) if old[r*10:(r+1)*10]!=image[r*10:(r+1)*10]]
        sparse=(codec.pack_hello(self.node_id,self.capabilities,self.anchor_hash,0),)+tuple(codec.pack_fax_delta(r,bytes(a^b for a,b in zip(old[r*10:(r+1)*10],image[r*10:(r+1)*10]))) for r in changed)
        if len(sparse)>=61:
            frames=(codec.pack_hello(self.node_id,self.capabilities,self.anchor_hash,0),)+tuple(codec.pack_fax_delta(r,image[r*10:(r+1)*10]) for r in range(60))
            kind="snapshot"; reason="sparse update does not save frames"
        else: frames=sparse; kind="sparse"; reason=f"{len(changed)} changed rows"
        self.sent[peer_id]=image; self.confirmed.pop(peer_id,None)
        return FaxPlan(kind,frames,reason+"; confirmation required before next sparse update")

# Audio FSK transport. It carries a canonical frame; the caller performs engine admission.
AUDIO_RATE,AUDIO_SYMBOL_RATE=48000,1200
AUDIO_MARK_HZ,AUDIO_SPACE_HZ=1200,2200
AUDIO_PREAMBLE,AUDIO_SYNC=bytes([0x55]*8),bytes.fromhex("D391")
def audio_envelope(frame):
    if len(frame)!=13 or codec.decode(frame,strict=False) is None: raise ValueError("valid RP13 frame required")
    return AUDIO_PREAMBLE+AUDIO_SYNC+frame+crc16(frame).to_bytes(2,"big")
def audio_modulate_pcm(frame,amplitude=12000):
    if not 1<=amplitude<=32767: raise ValueError("amplitude out of range")
    out=bytearray(); phase=0.0
    for byte in audio_envelope(frame):
        for shift in range(7,-1,-1):
            freq=AUDIO_MARK_HZ if (byte>>shift)&1 else AUDIO_SPACE_HZ
            step=2*math.pi*freq/AUDIO_RATE
            for _ in range(40):
                out.extend(struct.pack("<h",int(amplitude*math.sin(phase))))
                phase=(phase+step)%(2*math.pi)
    return bytes(out)
def audio_demodulate_pcm(pcm):
    if len(pcm)%2: raise ValueError("odd PCM byte count")
    samples=struct.unpack("<"+"h"*(len(pcm)//2),pcm); sps=40
    nbits=len(audio_envelope(bytes([1])+bytes(12)))*8; required=nbits*sps
    if len(samples)<required: raise ValueError("truncated audio")
    def energy(win,freq):
        omega=2*math.pi*freq/AUDIO_RATE; coeff=2*math.cos(omega); q1=q2=0.0
        for x in win:
            q0=x+coeff*q1-q2; q2,q1=q1,q0
        return q1*q1+q2*q2-coeff*q1*q2
    prefix=AUDIO_PREAMBLE+AUDIO_SYNC
    for offset in range(sps):
        if len(samples)-offset<required: continue
        raw=bytearray()
        for bit in range(nbits):
            win=samples[offset+bit*sps:offset+(bit+1)*sps]
            b=1 if energy(win,AUDIO_MARK_HZ)>energy(win,AUDIO_SPACE_HZ) else 0
            if bit%8==0: raw.append(0)
            raw[-1]=((raw[-1]<<1)|b)&255
        data=bytes(raw)
        if data[:len(prefix)]!=prefix: continue
        frame=data[len(prefix):len(prefix)+13]; c=data[len(prefix)+13:len(prefix)+15]
        if len(frame)==13 and len(c)==2 and int.from_bytes(c,"big")==crc16(frame) and codec.decode(frame,strict=False): return frame
    raise ValueError("audio preamble/sync/CRC not found")

def audio_band_share(pcm,freq):
    if len(pcm)%2: raise ValueError("odd PCM byte count")
    samples=struct.unpack("<"+"h"*(len(pcm)//2),pcm)
    total=sum(x*x for x in samples) or 1
    n=len(samples)
    if not n: return 0.0
    k=round(n*freq/AUDIO_RATE); omega=2*math.pi*k/n; coeff=2*math.cos(omega); q1=q2=0.0
    for x in samples:
        q0=x+coeff*q1-q2; q2,q1=q1,q0
    power=q1*q1+q2*q2-coeff*q1*q2
    return max(0.0,power*2/(total*n))
def audio_receive_pcm(pcm,*,talkoff_ratio=0.5,signals=None):
    """Decode FSK; optional 2600 Hz preamble wakes receiver but grants no authority."""
    raw=bytes(pcm)
    head_samples=AUDIO_RATE*160//1000
    head=raw[:head_samples*2]
    has_wake=len(head)>=head_samples*2 and audio_band_share(head,2600)>0.5
    payload=raw[head_samples*2:] if has_wake else raw
    if has_wake and signals is not None: signals.post("seize",frequency_hz=2600)
    try:
        window=AUDIO_RATE*20//1000
        samples=struct.unpack("<"+"h"*(len(payload)//2),payload[:len(payload)//2*2])
        consecutive=0
        for start in range(0,max(1,len(samples)-window+1),window):
            chunk=samples[start:start+window]
            if len(chunk)==window:
                block=struct.pack("<"+"h"*len(chunk),*chunk)
                energy=sum(x*x for x in chunk)
                if energy>1000*len(chunk) and audio_band_share(block,2600)>talkoff_ratio:
                    consecutive+=1
                    if consecutive>=3:
                        raise ValueError("talk-off: sustained 2600 Hz energy inside data burst")
                else:
                    consecutive=0
        frame=audio_demodulate_pcm(payload)
    except Exception:
        if has_wake and signals is not None: signals.post("busy",reason="decode-rejected")
        raise
    if has_wake and signals is not None: signals.post("release")
    return frame
def audio_seize_tone(ms=120,amplitude=9000):
    """2600 Hz attention only; never a command or authentication token."""
    if not 1<=int(ms)<=1000 or not 1<=int(amplitude)<=32767: raise ValueError("tone parameters out of range")
    n=AUDIO_RATE*int(ms)//1000
    return struct.pack("<"+"h"*n,*(int(amplitude*math.sin(2*math.pi*2600*i/AUDIO_RATE)) for i in range(n)))

def audio_receive_into_runtime(pcm,*,runtime,now_ms,endpoint,via=0,signals=None):
    """Decode one audio FSK frame and admit it through the shared runtime."""
    frame=audio_receive_pcm(pcm,signals=signals)
    return runtime.process_frame(frame,now_ms=int(now_ms),transport="audio",endpoint=endpoint,via=via)

def ingest_routed_frame(runtime,frame,*,now_ms,transport,endpoint,via=0):
    """Convenience destination callback for RouteNode.deliver."""
    return runtime.process_frame(frame,now_ms=int(now_ms),transport=transport,endpoint=endpoint,via=via)

def content_digest(content):
    """Full SHA-256 content identity; do not use the legacy 30-bit sigil as authority."""
    return hashlib.sha256(bytes(content)).hexdigest()

@dataclass
class PendingRoute:
    destination:int
    frame:bytes
    deadline_ms:int=0
    direct_left:int=2
    flood_left:int=1
    mode:str=""
    attempts:list=field(default_factory=list)
    active_ids:set=field(default_factory=set)
    message_id:int=0

class RouteNode:
    """End-to-end route discovery and retry state machine.

    A logical delivery keeps one message ID across retries. Relay duplicate
    suppression expires before the sender retry interval; destinations cache the
    delivered frame and resend the same receipt without redelivering it. A missing report is unconfirmed,
    never proof that a link failed. RP13 v1 path IDs are still unauthenticated
    claims and must not grant relay authorization.
    """
    def __init__(self,node_id,send,*,relay_enabled=False,exchange=None,deliver=None,
                 hop_limit=6,timeout_ms=4000,direct_tries=2,flood_tries=1,seen_limit=8192):
        if not 1<=node_id<=0xFFFE or not 1<=hop_limit<=255 or timeout_ms<1 or seen_limit<1 or direct_tries<0 or flood_tries<0:
            raise ValueError("invalid route node configuration")
        self.node_id=node_id; self.send=send; self.relay_enabled=bool(relay_enabled)
        self.exchange=exchange; self.deliver=deliver or (lambda src,frame,env:None)
        self.hop_limit=hop_limit; self.timeout_ms=timeout_ms
        self.direct_tries=direct_tries; self.flood_tries=flood_tries
        self.paths={}; self.pending={}; self.pending_by_id={}
        self.seen=OrderedDict(); self.delivered=OrderedDict()
        self.seen_limit=seen_limit; self.seen_ttl_ms=max(1,timeout_ms//2); self.next_id=1; self.events=[]
    def reset_path(self,destination):
        self.paths.pop(destination,None); self.events.append(("reset",destination))
    def _new_id(self):
        for _ in range(0xFFFF):
            value=self.next_id
            self.next_id=self.next_id%0xFFFF+1
            if value not in self.pending_by_id: return value
        raise RuntimeError("all route transaction IDs are in use")
    def _lease_gone(self,relay_id,now_ms):
        if self.exchange is None: return False
        node=getattr(self.exchange,"nodes",{}).get(relay_id)
        return node is None or int(now_ms)-getattr(node,"last_seen_ms",0)>=getattr(self.exchange,"lease_ms",45000)
    def message(self,destination,frame,now_ms):
        raw=bytes(frame)
        if not 1<=destination<=0xFFFE or destination==self.node_id or len(raw)!=13 or codec.decode(raw,strict=False) is None:
            raise ValueError("valid destination and canonical RP13 frame required")
        pending=PendingRoute(destination,raw,direct_left=self.direct_tries,flood_left=self.flood_tries,message_id=self._new_id())
        self.pending[id(pending)]=pending
        return self._attempt(pending,int(now_ms))
    def _attempt(self,p,now_ms):
        path=self.paths.get(p.destination)
        note={}
        if path and p.direct_left>0 and self._lease_gone(path[0],now_ms):
            note["skipped_direct"]=True; p.direct_left=0
            if self.exchange is not None and hasattr(self.exchange,"articulation_points") and path[0] in self.exchange.articulation_points():
                note["warning"]="saved relay is a predicted single point of failure; flooding may not find an alternate"
        if path and p.direct_left>0:
            p.direct_left-=1; p.mode="direct"
            env=RouteEnvelope(ROUTE_DIRECT,self.node_id,p.destination,p.message_id,len(path)+1,list(path),frame=p.frame)
        elif p.flood_left>0:
            p.flood_left-=1; p.mode="flood"
            env=RouteEnvelope(ROUTE_FLOOD,self.node_id,p.destination,p.message_id,self.hop_limit,[],frame=p.frame)
        else:
            self.pending.pop(id(p),None)
            for active in list(p.active_ids): self.pending_by_id.pop(active,None)
            self.events.append(("unconfirmed",p.destination))
            return {"mode":"unconfirmed","why":"no destination report; no link is blamed",**note}
        mid=env.message_id; p.active_ids.add(mid); self.pending_by_id[mid]=(p,p.mode,list(path or []))
        p.deadline_ms=now_ms+self.timeout_ms; p.attempts.append(p.mode)
        self.events.append((p.mode,p.destination,mid)); self.send(env.pack())
        return {"msg_id":mid,"mode":p.mode,**note}
    def tick(self,now_ms):
        due=[]
        unique={id(p):p for p in self.pending.values()}
        for p in unique.values():
            if now_ms>=p.deadline_ms: due.append(self._attempt(p,int(now_ms)))
        return due
    def receive(self,raw,now_ms):
        try: env=RouteEnvelope.unpack(raw)
        except (ValueError,IndexError,struct.error): return None
        if env.destination==self.node_id:
            if env.kind==ROUTE_REPORT:
                entry=self.pending_by_id.get(env.message_id)
                if entry is None: return None
                p,attempt_mode,attempted_path=entry
                if p.destination!=env.source: return None
                self.pending_by_id.pop(env.message_id,None)
                for mid in list(p.active_ids): self.pending_by_id.pop(mid,None)
                self.pending.pop(id(p),None)
                old=self.paths.get(p.destination)
                if env.forward_path is None:
                    if not attempted_path: return None
                    learned=list(attempted_path)
                else: learned=list(env.forward_path)
                self.paths[p.destination]=learned
                if self.exchange is not None and hasattr(self.exchange,"observe_path"):
                    self.exchange.observe_path([self.node_id]+learned+[p.destination],now_ms=int(now_ms))
                self.events.append(("confirmed",p.destination,env.message_id,learned))
                return {"confirmed":env.message_id,"path":learned,"attempts":list(p.attempts)}
            if env.kind not in (ROUTE_FLOOD,ROUTE_DIRECT): return None
            key=(env.source,env.message_id)
            prior=self.delivered.get(key)
            if prior is not None:
                if prior[0] != env.frame: return None
                report=prior[1]
            else:
                try: self.deliver(env.source,env.frame,env)
                except Exception: return None
                forward=list(env.path) if env.kind==ROUTE_FLOOD else None
                report=RouteEnvelope(ROUTE_REPORT,self.node_id,env.source,env.message_id,
                                     self.hop_limit,[],forward,b"").pack()
                self.delivered[key]=(env.frame,report)
                while len(self.delivered)>self.seen_limit: self.delivered.popitem(last=False)
            self.send(report)
            return {"delivered":env.message_id,"duplicate":prior is not None}
        if not self.relay_enabled or env.source==self.node_id or env.hops_left<=1: return None
        if env.kind==ROUTE_DIRECT:
            if not env.path or env.path[0]!=self.node_id: return None
            path=env.path[1:]
        elif env.kind in (ROUTE_FLOOD,ROUTE_REPORT):
            key=(env.kind,env.source,env.message_id)
            for stale_key,seen_at in list(self.seen.items()):
                if int(now_ms)-seen_at>=self.seen_ttl_ms: self.seen.pop(stale_key,None)
            if key in self.seen or self.node_id in env.path or len(env.path)>=ROUTE_MAX_PATH: return None
            self.seen[key]=int(now_ms)
            while len(self.seen)>self.seen_limit: self.seen.popitem(last=False)
            path=env.path+[self.node_id]
        else: return None
        forwarded=RouteEnvelope(env.kind,env.source,env.destination,env.message_id,
                                env.hops_left-1,path,env.forward_path,env.frame)
        self.send(forwarded.pack()); return "relayed"


class BellContentStore:
    """Local content-addressed Bell primitive using full SHA-256 digests.

    This intentionally does not reuse BlueBox's six-character 30-bit sigil as
    an identity or authenticity token. It is a storage primitive, not a wire
    protocol or proof of publisher identity.
    """
    def __init__(self,*,max_items=256,max_bytes=1_048_576):
        if max_items<1 or max_bytes<1: raise ValueError("store bounds must be positive")
        self.max_items=max_items; self.max_bytes=max_bytes; self.items=OrderedDict(); self.total_bytes=0
    def offer(self,content):
        raw=bytes(content)
        if len(raw)>self.max_bytes: raise ValueError("content exceeds store byte limit")
        digest=content_digest(raw)
        old=self.items.pop(digest,None)
        if old is not None: self.total_bytes-=len(old)
        self.items[digest]=raw; self.total_bytes+=len(raw)
        while len(self.items)>self.max_items or self.total_bytes>self.max_bytes:
            _,removed=self.items.popitem(last=False); self.total_bytes-=len(removed)
        return digest
    def get(self,digest):
        if not isinstance(digest,str) or len(digest)!=64 or any(c not in "0123456789abcdef" for c in digest):
            raise ValueError("expected lowercase SHA-256 hex digest")
        value=self.items.get(digest)
        if value is not None: self.items.move_to_end(digest)
        return value
    def chunks(self,digest,*,chunk_bytes=512):
        if not 1<=chunk_bytes<=4096: raise ValueError("chunk_bytes out of range")
        value=self.get(digest)
        if value is None: return None
        return [value[i:i+chunk_bytes] for i in range(0,len(value),chunk_bytes)] or [b""]
    @staticmethod
    def assemble(digest,chunks):
        raw=b"".join(bytes(c) for c in chunks)
        if content_digest(raw)!=digest: raise ValueError("content digest mismatch")
        return raw


# ---------- Bell: content discovery over admitted WEB frames ----------

BELL_TEMPLATE=0xB1
BELL_REPLY_TEMPLATE=0xB2
BELL_PAGE=1
BELL_ASK_ACTION=1
BELL_CHUNK_BYTES=6
BELL_MAX_BYTES=245*BELL_CHUNK_BYTES
_BELL32="0123456789ABCDEFGHJKMNPQRSTVWXYZ"

def bell_sigil(content):
    """30-bit routing hint used by the legacy six-character Bell wire slug.

    This is deliberately only a lookup hint, never an authentication token.
    Replies also carry a full SHA-256 digest for end-to-end corruption checks.
    """
    value=int.from_bytes(hashlib.sha256(bytes(content)).digest()[:4],"big")>>2
    return "".join(_BELL32[(value>>(5*i))&31] for i in range(5,-1,-1))

def bell_is_sigil(value):
    return isinstance(value,str) and len(value)==6 and all(c in _BELL32 for c in value)

@dataclass
class BellRing:
    sigil:str
    nonce:int
    asked_at_ms:int
    deadline_ms:int
    heard:set=field(default_factory=set)
    outcomes:dict=field(default_factory=dict)
    content:bytes|None=None
    digests:set=field(default_factory=set)

class BellService:
    """Bell responder/asker that uses the caller's existing LWebMapRuntime.

    It registers two WEB templates on that runtime's one RP13 engine. Remote
    BELL beacons are observed but not opened as local WEB_ACTION pages; this
    avoids page-id ambiguity between peers that all use BELL_PAGE=1.
    """
    def __init__(self,runtime,node_id,*,rng=None):
        if not 1<=int(node_id)<=0xFFFE: raise ValueError("invalid Bell node ID")
        self.runtime=runtime; self.engine=runtime.rp13_engine; self.node_id=int(node_id)
        self.engine.register_template(BELL_TEMPLATE,slots=(1,),actions=(BELL_ASK_ACTION,))
        self.engine.register_template(BELL_REPLY_TEMPLATE,slots=range(1,255))
        self.rng=rng or random.Random()
        self.known={}; self.rings={}; self.store=BellContentStore()
        self.short_index={}
    def offer(self,content):
        raw=bytes(content)
        if len(raw)>BELL_MAX_BYTES: raise ValueError("split large content with bell_constellation")
        digest=self.store.offer(raw); short=bell_sigil(raw)
        if short not in self.short_index: self.short_index[short]=digest
        elif self.short_index[short]!=digest: self.short_index[short]=None
        return short
    def offer_constellation(self,content):
        root,mapping=bell_constellation(content)
        for part in mapping.values(): self.offer(part)
        return root
    def beacon(self,now_ms,*,uptime_s=0):
        hello=codec.pack_hello(self.node_id,codec.CAP_WEB,self.engine.anchor_hash,int(uptime_s)&0xFFFFFFFF)
        page=codec.pack_web_open(BELL_PAGE,BELL_TEMPLATE,self.node_id,0,0,"BELL")
        self.runtime.process_frame(page,now_ms=int(now_ms),peer_context={"node_id":self.node_id})
        return [hello,page]
    def ring(self,short_sigil,now_ms,*,wait_ms=3000):
        if not bell_is_sigil(short_sigil): raise ValueError("invalid Bell sigil")
        if not 1<=int(wait_ms)<=60000: raise ValueError("wait_ms out of range")
        occupied={2+n%253 for n in self.rings}
        nonce=None
        for _ in range(65536):
            candidate=self.rng.randrange(0,65536)
            if candidate not in self.rings and 2+candidate%253 not in occupied:
                nonce=candidate; break
        if nonce is None: raise RuntimeError("all Bell reply page IDs are busy")
        self.rings[nonce]=BellRing(short_sigil,nonce,int(now_ms),int(now_ms)+int(wait_ms),
                                   heard={n for n in self.known if n!=self.node_id})
        return codec.pack_web_action(BELL_PAGE,BELL_ASK_ACTION,self.node_id,
                                     short_sigil.encode("ascii")+nonce.to_bytes(2,"big"))
    def _reply(self,short_sigil,nonce):
        digest=self.short_index.get(short_sigil)
        data=self.store.get(digest) if digest else None
        page=2+nonce%253
        if data is None:
            return [codec.pack_web_open(page,BELL_REPLY_TEMPLATE,self.node_id,0,0,short_sigil),
                    codec.pack_web_patch_ex(self.node_id,page,1,"NONE")]
        digest=hashlib.sha256(data).hexdigest()
        frames=[codec.pack_web_open(page,BELL_REPLY_TEMPLATE,self.node_id,0,1,short_sigil),
                codec.pack_web_patch_ex(self.node_id,page,1,f"HAVE{len(data)}")]
        for i in range(8):
            frames.append(codec.pack_web_patch_ex(self.node_id,page,2+i,digest[i*8:(i+1)*8]))
        chunks=[data[i:i+BELL_CHUNK_BYTES] for i in range(0,len(data),BELL_CHUNK_BYTES)]
        for i,chunk in enumerate(chunks):
            frames.append(codec.pack_web_patch_ex(self.node_id,page,10+i,
                base64.urlsafe_b64encode(chunk).decode("ascii").rstrip("=")))
        return frames
    def hear(self,frame,*,now_ms,transport,endpoint,via=0):
        raw=bytes(frame); decoded=codec.decode(raw,strict=False)
        if decoded is None: return None
        if decoded["opcode"]==codec.OP_WEB_OPEN and decoded["page_id"]==BELL_PAGE and decoded["tpl_id"]==BELL_TEMPLATE:
            node=decoded["node_id"]
            if 1<=node<=0xFFFE and decoded["slug_short"]=="BELL":
                self.known[node]=int(now_ms)
            return []
        result=self.runtime.process_frame(raw,now_ms=int(now_ms),transport=transport,
                                          endpoint=endpoint,via=via)
        engine_result=getattr(result,"engine_result",None)
        if not getattr(engine_result,"accepted",False): return []
        if decoded["opcode"]==codec.OP_HELLO:
            self.known[decoded["node_id"]]=int(now_ms)
            return []
        if decoded["opcode"]!=codec.OP_WEB_ACTION: return []
        outcome=getattr(engine_result,"outcome",None)
        value=getattr(outcome,"value",None)
        if not isinstance(value,dict) or value.get("action_id")!=BELL_ASK_ACTION: return []
        sender=int(value.get("sender_id",0))
        if sender==self.node_id: return []
        args=bytes(value.get("args",b""))
        if len(args)!=8: return []
        short=args[:6].decode("ascii","ignore")
        if not bell_is_sigil(short): return []
        nonce=int.from_bytes(args[6:8],"big")
        return self._reply(short,nonce)
    def settle(self,now_ms,*,force=False):
        done=[]; pages=self.engine.state.pages
        for nonce,ring in list(self.rings.items()):
            page_id=2+nonce%253
            partial=set()
            for (node,pid),entry in list(pages.items()):
                if pid!=page_id or entry.template_id!=BELL_REPLY_TEMPLATE or node in ring.outcomes:
                    continue
                if entry.expires_at_ms < ring.asked_at_ms+self.engine.state.page_lease_ms: continue
                status=entry.slots.get(1)
                if status=="NONE":
                    ring.outcomes[node]="NONE"
                elif isinstance(status,str) and status.startswith("HAVE"):
                    try: length=int(status[4:])
                    except ValueError:
                        ring.outcomes[node]="BAD"; continue
                    if not 0<=length<=BELL_MAX_BYTES:
                        ring.outcomes[node]="BAD"; continue
                    digest="".join(str(entry.slots.get(2+i,"")) for i in range(8))
                    count=(length+BELL_CHUNK_BYTES-1)//BELL_CHUNK_BYTES
                    if len(digest)!=64 or not all(10+i in entry.slots for i in range(count)):
                        partial.add(node); continue
                    try:
                        raw=b"".join(base64.urlsafe_b64decode(str(entry.slots[10+i])+"="*(-len(str(entry.slots[10+i]))%4))
                                     for i in range(count))[:length]
                    except Exception:
                        ring.outcomes[node]="BAD"; continue
                    if hashlib.sha256(raw).hexdigest()==digest and bell_sigil(raw)==ring.sigil:
                        ring.digests.add(digest)
                        if len(ring.digests)>1:
                            ring.outcomes[node]="AMBIGUOUS"
                            for prior_node,prior_status in list(ring.outcomes.items()):
                                if prior_status=="HAVE": ring.outcomes[prior_node]="AMBIGUOUS"
                            ring.content=None
                        else:
                            ring.outcomes[node]="HAVE"; ring.content=raw
                    else: ring.outcomes[node]="BAD"
            if force or int(now_ms)>=ring.deadline_ms:
                for node in partial: ring.outcomes[node]="BAD"
                for node in ring.heard-set(ring.outcomes): ring.outcomes[node]="SILENT"
                done.append({"sigil":ring.sigil,"nonce":nonce,"outcomes":dict(ring.outcomes),
                             "content":ring.content,"deadline_ms":ring.deadline_ms})
                self.rings.pop(nonce,None)
        return done

def bell_constellation(content,*,part_bytes=BELL_MAX_BYTES-64):
    """Build a full-SHA-256 manifest and collision-checked short-sigil part map."""
    raw=bytes(content)
    if not 1<=part_bytes<=BELL_MAX_BYTES-64: raise ValueError("part_bytes out of range")
    parts=[raw[i:i+part_bytes] for i in range(0,len(raw),part_bytes)] or [b""]
    short_parts=[bell_sigil(p) for p in parts]
    mapping={}
    for short,part in zip(short_parts,parts):
        if short in mapping and mapping[short]!=part: raise ValueError("30-bit Bell sigil collision between parts")
        mapping[short]=part
    manifest=("BXC2 "+str(len(raw))+" "+hashlib.sha256(raw).hexdigest()+" "+" ".join(short_parts)).encode("ascii")
    if len(manifest)>BELL_MAX_BYTES: raise ValueError("manifest exceeds Bell page capacity")
    root=bell_sigil(manifest)
    if root in mapping and mapping[root]!=manifest: raise ValueError("Bell manifest sigil collision")
    mapping[root]=manifest
    return root,mapping

def bell_assemble(manifest,parts):
    fields=bytes(manifest).decode("ascii").split()
    if len(fields)<4 or fields[0]!="BXC2": raise ValueError("invalid Bell constellation manifest")
    length=int(fields[1]); expected=fields[2]; ids=fields[3:]
    raw=b"".join(bytes(parts[s]) for s in ids)
    if len(raw)!=length or hashlib.sha256(raw).hexdigest()!=expected: raise ValueError("Bell constellation digest mismatch")
    return raw

class SignalChannel:
    """Out-of-band supervision; events are never interpreted as payload commands."""
    ALLOWED={"seize","release","busy"}
    def __init__(self): self.events=[]
    def post(self,kind,**detail):
        if kind not in self.ALLOWED: raise ValueError("unknown supervisory event")
        self.events.append({"kind":kind,**detail})

