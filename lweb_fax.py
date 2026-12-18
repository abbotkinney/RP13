"""LWeb digital-fax resources, authenticated reconstruction and durable custody."""
from __future__ import annotations
from dataclasses import dataclass
import hashlib,re,sqlite3,threading,struct
from typing import Any,Callable,Iterable
import rp13_codec as codec
MAGIC=b"LWFB";VERSION=1;RECEIPT_MAGIC=b"LWFR"
HEADER=struct.Struct(">4sBB16sHH32s32sQH8sB")
RECEIPT=struct.Struct(">4sB16sHH32s32s8sQH32s")
DOMAIN=b"LWEB-FAX-RECONSTRUCTION-RECEIPT-V1\x00"
HEX64=re.compile(r"[0-9a-f]{64}\Z")
ROWS=60;FRAMEBUFFER_BYTES=600;MAX_HOPS=32
class FaxError(ValueError): pass
def node_id(value:int,field:str)->int:
    if isinstance(value,bool) or not isinstance(value,int) or not 1<=value<=0xFFFE: raise FaxError(f"{field} must be in 1..65534")
    return value
def cid_bytes(value:str,field:str)->bytes:
    if not isinstance(value,str) or not HEX64.fullmatch(value): raise FaxError(f"{field} must be lowercase SHA-256")
    return bytes.fromhex(value)
def row_bitmap(rows:Iterable[int])->bytes:
    out=bytearray(8)
    for row in rows:
        if isinstance(row,bool) or not isinstance(row,int) or not 0<=row<ROWS: raise FaxError("row index must be 0..59")
        out[row//8]|=1<<(7-row%8)
    return bytes(out)
@dataclass(frozen=True)
class FaxBundle:
    transfer_id:bytes
    origin_id:int
    destination_id:int
    baseline_cid:str
    frames:tuple[bytes,...]
    issued_at:int
    provenance:tuple[int,...]=()
    result_cid:str|None=None
    def __post_init__(self):
        if not isinstance(self.transfer_id,bytes) or len(self.transfer_id)!=16: raise FaxError("transfer_id must be 16 bytes")
        node_id(self.origin_id,"origin_id");node_id(self.destination_id,"destination_id");cid_bytes(self.baseline_cid,"baseline_cid")
        if self.result_cid is not None:cid_bytes(self.result_cid,"result_cid")
        if isinstance(self.issued_at,bool) or not isinstance(self.issued_at,int) or self.issued_at<0:raise FaxError("invalid issued_at")
        if not 1<=len(self.frames)<=ROWS:raise FaxError("bundle must contain 1..60 rows")
        ids=[]
        for frame in self.frames:
            if not isinstance(frame,bytes) or len(frame)!=13:raise FaxError("RP13 frame must be exactly 13 bytes")
            d=codec.decode(frame,strict=False)
            if d is None or d["opcode"]!=codec.OP_FAX_DELTA:raise FaxError("bundle accepts only valid FAX_DELTA frames")
            if d["row_y"]>=ROWS:raise FaxError("FAX row must be 0..59")
            ids.append(d["row_y"])
        if len(set(ids))!=len(ids):raise FaxError("duplicate XOR rows are forbidden")
        if tuple(ids)!=tuple(sorted(ids)):raise FaxError("rows must be ordered ascending")
        hops=self.provenance or (self.origin_id,)
        if not 1<=len(hops)<=MAX_HOPS:raise FaxError("provenance must contain 1..32 nodes")
        hops=tuple(node_id(x,"provenance node") for x in hops)
        if hops[0]!=self.origin_id or len(set(hops))!=len(hops):raise FaxError("provenance must start at origin and contain no loops")
        object.__setattr__(self,"provenance",hops)
    @property
    def rows(self):return tuple(codec.decode(f)["row_y"] for f in self.frames)
    @property
    def complete_frame(self):return self.rows==tuple(range(ROWS))
    @property
    def row_bitmap(self):return row_bitmap(self.rows)
    def encode(self)->bytes:
        flags=1 if self.result_cid else 0
        result=cid_bytes(self.result_cid,"result_cid") if self.result_cid else bytes(32)
        head=HEADER.pack(MAGIC,VERSION,flags,self.transfer_id,self.origin_id,self.destination_id,cid_bytes(self.baseline_cid,"baseline_cid"),result,self.issued_at,len(self.frames),self.row_bitmap,len(self.provenance))
        return head+b"".join(x.to_bytes(2,"big") for x in self.provenance)+b"".join(self.frames)
    @classmethod
    def decode(cls,raw:bytes)->"FaxBundle":
        data=bytes(raw)
        if len(data)<HEADER.size:raise FaxError("truncated LWFB bundle")
        magic,ver,flags,tid,origin,dest,base,result,issued,count,bitmap,hops=HEADER.unpack_from(data)
        if magic!=MAGIC or ver!=VERSION or flags&~1:raise FaxError("unsupported LWFB header")
        if not 1<=count<=ROWS or not 1<=hops<=MAX_HOPS:raise FaxError("invalid bundle counts")
        if len(data)!=HEADER.size+hops*2+count*13:raise FaxError("bundle length/header mismatch")
        off=HEADER.size;provenance=tuple(int.from_bytes(data[off+i*2:off+i*2+2],"big") for i in range(hops));off+=hops*2
        frames=tuple(data[off+i*13:off+(i+1)*13] for i in range(count))
        obj=cls(tid,origin,dest,base.hex(),frames,issued,provenance,result.hex() if flags&1 else None)
        if obj.row_bitmap!=bitmap:raise FaxError("row bitmap/frame mismatch")
        if not flags&1 and result!=bytes(32):raise FaxError("absent result CID must be zero")
        return obj
@dataclass(frozen=True)
class FaxReceipt:
    transfer_id:bytes;origin_id:int;receiver_id:int;baseline_cid:str;result_cid:str
    row_bitmap:bytes;issued_at:int;frame_count:int;public_key:bytes;signature:bytes
    def unsigned_bytes(self)->bytes:
        if len(self.transfer_id)!=16 or len(self.row_bitmap)!=8 or len(self.public_key)!=32:raise FaxError("invalid receipt field length")
        return RECEIPT.pack(RECEIPT_MAGIC,VERSION,self.transfer_id,node_id(self.origin_id,"origin"),node_id(self.receiver_id,"receiver"),cid_bytes(self.baseline_cid,"baseline"),cid_bytes(self.result_cid,"result"),self.row_bitmap,self.issued_at,self.frame_count,self.public_key)
    def encode(self)->bytes:
        if len(self.signature)!=64:raise FaxError("Ed25519 signature must be 64 bytes")
        return self.unsigned_bytes()+self.signature
    @classmethod
    def decode(cls,raw:bytes)->"FaxReceipt":
        data=bytes(raw)
        if len(data)!=RECEIPT.size+64:raise FaxError("invalid receipt length")
        magic,ver,tid,origin,receiver,base,result,bitmap,issued,count,pub=RECEIPT.unpack_from(data)
        if magic!=RECEIPT_MAGIC or ver!=VERSION:raise FaxError("unsupported receipt")
        if count!=ROWS or bitmap!=row_bitmap(range(ROWS)):raise FaxError("receipt does not cover all 60 rows")
        return cls(tid,origin,receiver,base.hex(),result.hex(),bitmap,issued,count,pub,data[RECEIPT.size:])
def sign_reconstruction_receipt(bundle:FaxBundle,framebuffer:bytes,receiver_id:int,issued_at:int,private_key)->bytes:
    if not bundle.complete_frame:raise FaxError("all 60 rows required")
    image=bytes(framebuffer)
    if len(image)!=FRAMEBUFFER_BYTES:raise FaxError("framebuffer must be 600 bytes")
    result=hashlib.sha256(image).hexdigest()
    if bundle.result_cid is not None and bundle.result_cid!=result:raise FaxError("reconstructed CID mismatch")
    from cryptography.hazmat.primitives import serialization
    pub=private_key.public_key().public_bytes(serialization.Encoding.Raw,serialization.PublicFormat.Raw)
    r=FaxReceipt(bundle.transfer_id,bundle.origin_id,node_id(receiver_id,"receiver"),bundle.baseline_cid,result,bundle.row_bitmap,issued_at,ROWS,pub,bytes(64))
    sig=private_key.sign(DOMAIN+r.unsigned_bytes())
    return FaxReceipt(**{**r.__dict__,"signature":sig}).encode()
def verify_reconstruction_receipt(raw:bytes,trusted_key:bytes)->FaxReceipt:
    r=FaxReceipt.decode(raw)
    if not isinstance(trusted_key,bytes) or len(trusted_key)!=32 or r.public_key!=trusted_key:raise FaxError("untrusted receipt signer")
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
    try:Ed25519PublicKey.from_public_bytes(trusted_key).verify(r.signature,DOMAIN+r.unsigned_bytes())
    except Exception as exc:raise FaxError("receipt signature verification failed") from exc
    return r
class DurableFaxCustodyStore:
    NEXT={"QUEUED":"TRANSMITTED","TRANSMITTED":"RECONSTRUCTED","RECONSTRUCTED":"VERIFIED"}
    def __init__(self,path:str):
        self.path=path;self.lock=threading.RLock();self.db=sqlite3.connect(path,isolation_level=None,check_same_thread=False)
        self.db.execute("PRAGMA foreign_keys=ON");self.db.execute("PRAGMA busy_timeout=5000")
        if path!=":memory:":self.db.execute("PRAGMA journal_mode=WAL");self.db.execute("PRAGMA synchronous=FULL")
        self.db.executescript("""CREATE TABLE IF NOT EXISTS fax_transfers(transfer_id BLOB PRIMARY KEY,resource_name TEXT NOT NULL,bundle BLOB NOT NULL,state TEXT NOT NULL CHECK(state IN ('QUEUED','TRANSMITTED','RECONSTRUCTED','VERIFIED')),created_at INTEGER NOT NULL,updated_at INTEGER NOT NULL,receipt BLOB,released INTEGER NOT NULL DEFAULT 0 CHECK(released IN (0,1)),last_event_hash BLOB NOT NULL,event_seq INTEGER NOT NULL DEFAULT 0);CREATE TABLE IF NOT EXISTS fax_custody_events(transfer_id BLOB NOT NULL REFERENCES fax_transfers(transfer_id),seq INTEGER NOT NULL,node_id INTEGER NOT NULL,action TEXT NOT NULL,event_at INTEGER NOT NULL,detail BLOB NOT NULL,previous_hash BLOB NOT NULL,event_hash BLOB NOT NULL,PRIMARY KEY(transfer_id,seq));CREATE INDEX IF NOT EXISTS fax_pending_idx ON fax_transfers(state,released,created_at);""")
    def close(self):
        with self.lock:self.db.close()
    def _event(self,tid,node,action,at,detail=b""):
        seq,prev=self.db.execute("SELECT event_seq,last_event_hash FROM fax_transfers WHERE transfer_id=?",(tid,)).fetchone();seq+=1;prev=bytes(prev)
        name=action.encode("ascii");detail=bytes(detail)
        if len(name)>32 or len(detail)>4096:raise FaxError("event exceeds bounds")
        payload=tid+seq.to_bytes(8,"big")+node_id(node,"custody node").to_bytes(2,"big")+bytes([len(name)])+name+at.to_bytes(8,"big")+len(detail).to_bytes(2,"big")+detail
        digest=hashlib.sha256(prev+payload).digest()
        self.db.execute("INSERT INTO fax_custody_events VALUES(?,?,?,?,?,?,?,?)",(tid,seq,node,action,at,detail,prev,digest))
        self.db.execute("UPDATE fax_transfers SET event_seq=?,last_event_hash=?,updated_at=? WHERE transfer_id=?",(seq,digest,at,tid))
    def enqueue(self,bundle,resource_name,*,custody_node,now_s):
        raw=bundle.encode();node_id(custody_node,"custody node")
        if not isinstance(resource_name,str) or not resource_name.startswith("lweb://"):raise FaxError("canonical LWeb resource required")
        if isinstance(now_s,bool) or not isinstance(now_s,int) or now_s<0:raise FaxError("invalid timestamp")
        with self.lock:
            self.db.execute("BEGIN IMMEDIATE")
            try:
                old=self.db.execute("SELECT bundle FROM fax_transfers WHERE transfer_id=?",(bundle.transfer_id,)).fetchone()
                if old:
                    if bytes(old[0])!=raw:raise FaxError("transfer ID reused with different bytes")
                    self.db.execute("COMMIT");return
                self.db.execute("INSERT INTO fax_transfers(transfer_id,resource_name,bundle,state,created_at,updated_at,last_event_hash) VALUES(?,?,?,?,?,?,?)",(bundle.transfer_id,resource_name,raw,"QUEUED",now_s,now_s,bytes(32)))
                self._event(bundle.transfer_id,custody_node,"QUEUED",now_s);self.db.execute("COMMIT")
            except Exception:self.db.execute("ROLLBACK");raise
    def append_custody_hop(self,tid,node,*,now_s,detail=b""):
        with self.lock:
            self.db.execute("BEGIN IMMEDIATE")
            try:
                row=self.db.execute("SELECT state,released FROM fax_transfers WHERE transfer_id=?",(tid,)).fetchone()
                if row is None or row[1] or row[0]=="VERIFIED":raise FaxError("transfer is not in active custody")
                self._event(tid,node,"CUSTODY_HOP",now_s,detail);self.db.execute("COMMIT")
            except Exception:self.db.execute("ROLLBACK");raise
    def transition(self,tid,target,*,node,now_s,receipt=None):
        with self.lock:
            self.db.execute("BEGIN IMMEDIATE")
            try:
                row=self.db.execute("SELECT state,released FROM fax_transfers WHERE transfer_id=?",(tid,)).fetchone()
                if row is None:raise FaxError("unknown transfer")
                current,released=row
                if released or self.NEXT.get(current)!=target:raise FaxError(f"invalid transition {current} -> {target}")
                if target in ("RECONSTRUCTED","VERIFIED") and receipt is None:raise FaxError(f"{target} requires receipt")
                self.db.execute("UPDATE fax_transfers SET state=?,receipt=COALESCE(?,receipt),released=? WHERE transfer_id=?",(target,receipt,1 if target=="VERIFIED" else 0,tid))
                self._event(tid,node,target,now_s,receipt or b"");self.db.execute("COMMIT")
            except Exception:self.db.execute("ROLLBACK");raise
    def record_reconstructed(self,bundle,resource_name,receipt,*,receiver,now_s):
        record=self.get(bundle.transfer_id)
        if record is None:
            self.enqueue(bundle,resource_name,custody_node=receiver,now_s=now_s)
            record=self.get(bundle.transfer_id)
        if record["state"]=="QUEUED":
            self.transition(bundle.transfer_id,"TRANSMITTED",node=bundle.origin_id,now_s=now_s)
        self.transition(bundle.transfer_id,"RECONSTRUCTED",node=receiver,now_s=now_s,receipt=receipt)
    def verify_and_release(self,tid,receipt,trusted_key,*,relay,now_s):
        verified=verify_reconstruction_receipt(receipt,trusted_key);record=self.get(tid)
        if record is None:raise FaxError("unknown transfer")
        b=FaxBundle.decode(record["bundle"])
        if (verified.transfer_id!=tid or verified.origin_id!=b.origin_id or verified.receiver_id!=b.destination_id or verified.baseline_cid!=b.baseline_cid or verified.row_bitmap!=b.row_bitmap or (b.result_cid and verified.result_cid!=b.result_cid)):raise FaxError("receipt does not match bundle")
        self.transition(tid,"VERIFIED",node=relay,now_s=now_s,receipt=receipt);return verified
    def get(self,tid):
        with self.lock:r=self.db.execute("SELECT resource_name,bundle,state,created_at,updated_at,receipt,released,event_seq,last_event_hash FROM fax_transfers WHERE transfer_id=?",(tid,)).fetchone()
        if r is None:return None
        return {"resource_name":r[0],"bundle":bytes(r[1]),"state":r[2],"created_at":r[3],"updated_at":r[4],"receipt":bytes(r[5]) if r[5] is not None else None,"released":bool(r[6]),"event_count":r[7],"custody_chain_hash":bytes(r[8]).hex()}
    def pending(self,destination=None):
        with self.lock:rows=self.db.execute("SELECT transfer_id,resource_name,bundle,state,created_at,updated_at,released FROM fax_transfers WHERE released=0 ORDER BY created_at,transfer_id").fetchall()
        return tuple({"transfer_id":bytes(x[0]),"resource_name":x[1],"bundle":bytes(x[2]),"state":x[3],"created_at":x[4],"updated_at":x[5],"released":bool(x[6])} for x in rows if destination is None or FaxBundle.decode(bytes(x[2])).destination_id==destination)
    def events(self,tid):
        with self.lock:rows=self.db.execute("SELECT seq,node_id,action,event_at,detail,previous_hash,event_hash FROM fax_custody_events WHERE transfer_id=? ORDER BY seq",(tid,)).fetchall()
        return tuple({"seq":x[0],"node_id":x[1],"action":x[2],"at":x[3],"detail":bytes(x[4]),"previous_hash":bytes(x[5]).hex(),"event_hash":bytes(x[6]).hex()} for x in rows)
class LWebFaxService:
    def __init__(self,runtime,resources,custody,*,local_node_id,session_verifier,receipt_private_key):
        if not callable(getattr(runtime,"process_frame",None)) or resources is None:raise TypeError("Unified RP13/LWeb runtime required")
        if not callable(session_verifier):raise TypeError("RFC-0014 session verifier required")
        self.runtime=runtime;self.resources=resources;self.custody=custody;self.local_node_id=node_id(local_node_id,"local node")
        self.session_verifier=session_verifier;self.receipt_private_key=receipt_private_key
    def queue_for_delivery(self,bundle,resource_name,*,publisher,now_s,manifest_signature=None):
        name=self.resources.canonicalize(resource_name)
        self.resources.publish_local(name=name,body=bundle.encode(),revision=1,media_type="application/vnd.lweb.fax-bundle",issued_at=now_s,publisher=publisher,signature=manifest_signature)
        self.custody.enqueue(bundle,name,custody_node=self.local_node_id,now_s=now_s)
        return self.resources.rid_for(name)
    def receive_bundle(self,raw_bundle,*,hello_frame,baseline,session_context,now_ms,now_s,framebuffer_resource_name,publisher,manifest_signature=None):
        bundle=FaxBundle.decode(raw_bundle)
        if bundle.destination_id!=self.local_node_id:raise PermissionError("bundle addressed to another node")
        if self.session_verifier(session_context,bundle.origin_id) is not True:raise PermissionError("RFC-0014 session did not authenticate bundle origin")
        hello=codec.decode(hello_frame,strict=False)
        if hello is None or hello["opcode"]!=codec.OP_HELLO or hello["node_id"]!=bundle.origin_id:raise FaxError("session HELLO must identify bundle origin")
        base=bytes(baseline)
        if len(base)!=600 or hashlib.sha256(base).hexdigest()!=bundle.baseline_cid:raise FaxError("baseline bytes do not match CID")
        if not bundle.complete_frame:raise FaxError("full reconstruction requires all 60 unique rows")
        state=self.runtime.rp13_engine.state;previous=bytes(state.fax[bundle.origin_id]) if bundle.origin_id in state.fax else None
        state.install_fax_baseline(bundle.origin_id,base)
        hello_result=self.runtime.rp13_engine.process_frame(hello_frame,now_ms=now_ms,peer_context={"node_id":bundle.origin_id})
        if not hello_result.accepted:
            if previous is None:state.fax.pop(bundle.origin_id,None)
            else:state.fax[bundle.origin_id]=bytearray(previous)
            raise FaxError("RP13 HELLO rejected: "+hello_result.reason)
        try:
            for frame in bundle.frames:
                result=self.runtime.rp13_engine.process_frame(frame,now_ms=now_ms,peer_context={"node_id":bundle.origin_id})
                if not result.accepted:raise FaxError("RP13 FAX_DELTA rejected: "+result.reason)
            image=bytes(state.fax[bundle.origin_id]);receipt=sign_reconstruction_receipt(bundle,image,self.local_node_id,now_s,self.receipt_private_key)
            self.resources.publish_local(name=framebuffer_resource_name,body=image,revision=1,media_type="application/vnd.lweb.fax-framebuffer",issued_at=now_s,publisher=publisher,signature=manifest_signature)
            self.custody.record_reconstructed(bundle,framebuffer_resource_name,receipt,receiver=self.local_node_id,now_s=now_s)
            self.runtime.refresh_from_engine()
            self.runtime.record_fax_transfer({"transfer_id":bundle.transfer_id.hex(),"origin_id":bundle.origin_id,"destination_id":self.local_node_id,"baseline_cid":bundle.baseline_cid,"result_cid":hashlib.sha256(image).hexdigest(),"rows":len(bundle.frames),"state":"RECONSTRUCTED","transport":"authenticated-session"},observed_at_ms=now_ms)
            return receipt
        except Exception:
            if previous is None:state.fax.pop(bundle.origin_id,None)
            else:state.fax[bundle.origin_id]=bytearray(previous)
            raise
    def verify_delivery(self,tid,receipt,trusted_receiver_key,*,relay_id,now_s):
        verified=self.custody.verify_and_release(tid,receipt,trusted_receiver_key,relay=relay_id,now_s=now_s)
        b=FaxBundle.decode(self.custody.get(tid)["bundle"])
        self.runtime.record_fax_transfer({"transfer_id":tid.hex(),"origin_id":b.origin_id,"destination_id":b.destination_id,"baseline_cid":verified.baseline_cid,"result_cid":verified.result_cid,"rows":verified.frame_count,"state":"VERIFIED","transport":"signed-receipt"},observed_at_ms=now_s*1000)
        return verified
