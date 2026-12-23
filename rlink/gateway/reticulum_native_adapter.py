"""Reticulum/RNode runtime adapter using an existing local Reticulum shared instance.
Requires the RNS Python package and a configured rnsd/Reticulum shared instance.
"""
import hashlib, hmac, json, os, re, sqlite3, threading, time, urllib.request, urllib.error
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

HASH=re.compile(r"^[0-9a-fA-F]{32}$")
class ReticulumAdapter:
    def __init__(self,config_dir=None,allowlist=None,app_name="rlink",aspects=("gateway","message"),link_timeout=20,receipt_timeout=30):
        try:import RNS
        except ImportError as e:raise RuntimeError("Install rns from requirements-reticulum.txt on this gateway host") from e
        self.RNS=RNS
        self.rns=RNS.Reticulum(configdir=config_dir or os.environ.get("RETICULUM_CONFIG_DIR"),require_shared_instance=True)
        self.allowlist=set((allowlist or json.loads(os.environ.get("RLINK_RETICULUM_DESTINATIONS","[]"))))
        if not self.allowlist:raise ValueError("RLINK_RETICULUM_DESTINATIONS must contain explicitly authorized destination hashes")
        for h in self.allowlist:
            if not HASH.fullmatch(h):raise ValueError("Reticulum destination hashes must be 32 hexadecimal characters")
        self.max_payload=self.RNS.Packet.ENCRYPTED_MDU
        self.app_name=app_name;self.aspects=tuple(aspects);self.channel_id=".".join((app_name,*self.aspects));self.link_timeout=link_timeout;self.receipt_timeout=receipt_timeout
        self.links={};self.lock=threading.RLock();self.inbound=[];self.pending_receipts={};self.completed_receipts=[]
        self.state_path=os.environ.get("RLINK_RETICULUM_STATE_DB",os.path.expanduser("~/.local/state/rlink/reticulum-idempotency.sqlite3"))
        os.makedirs(os.path.dirname(os.path.abspath(self.state_path)),exist_ok=True)
        with sqlite3.connect(self.state_path) as state:
            state.execute("CREATE TABLE IF NOT EXISTS native_sends(message_id TEXT PRIMARY KEY,payload_hash TEXT NOT NULL,status TEXT NOT NULL,result TEXT,updated REAL NOT NULL)")
    def _open_link(self,destination_hash):
        if destination_hash not in self.allowlist:raise PermissionError("destination not allowlisted")
        raw=bytes.fromhex(destination_hash)
        if not self.RNS.Transport.has_path(raw):
            self.RNS.Transport.request_path(raw)
            deadline=time.monotonic()+self.link_timeout
            while not self.RNS.Transport.has_path(raw) and time.monotonic()<deadline:time.sleep(0.25)
        if not self.RNS.Transport.has_path(raw):raise TimeoutError("Reticulum path was not discovered")
        identity=self.RNS.Identity.recall(raw)
        if identity is None:raise TimeoutError("Reticulum identity was not available after path discovery")
        destination=self.RNS.Destination(identity,self.RNS.Destination.OUT,self.RNS.Destination.SINGLE,self.app_name,*self.aspects)
        established=threading.Event();closed=threading.Event()
        def on_established(link):
            def received(data,packet):
                raw_rssi=packet.get_rssi() if hasattr(packet,"get_rssi") else None
                rssi=round(raw_rssi) if raw_rssi is not None else None
                snr=packet.get_snr() if hasattr(packet,"get_snr") else None
                with self.lock:self.inbound.append({"source_id":destination_hash,"payload":bytes(data),"received_at":time.time(),"rssi_dbm":rssi,"snr_db":snr})
            link.set_packet_callback(received)
            established.set()
        def on_closed(link):closed.set()
        link=self.RNS.Link(destination,established_callback=on_established,closed_callback=on_closed)
        if not established.wait(self.link_timeout):raise TimeoutError("Reticulum link establishment timed out")
        with self.lock:self.links[destination_hash]=(link,closed)
        return link
    def send(self,destination_hash,payload,message_id=None):
        if not message_id:raise ValueError("message_id is required for durable Reticulum send idempotency")
        if not isinstance(message_id,str) or not message_id or len(message_id)>128:raise ValueError("message_id must be 1..128 characters")
        if destination_hash not in self.allowlist:raise PermissionError("destination not allowlisted")
        if not isinstance(payload,bytes) or not payload or len(payload)>self.max_payload:raise ValueError("Reticulum encrypted packet payload exceeds the runtime encrypted MDU")
        payload_hash=hashlib.sha256(destination_hash.encode()+b"\\0"+payload).hexdigest()
        with sqlite3.connect(self.state_path,timeout=10) as state:
            state.execute("BEGIN IMMEDIATE")
            row=state.execute("SELECT payload_hash,status,result FROM native_sends WHERE message_id=?",(message_id,)).fetchone()
            if row:
                if row[0]!=payload_hash:raise ValueError("message_id reused with different destination or payload")
                if row[2]:return json.loads(row[2])
                return {"status":"custody","idempotent_replay":True,"message_id":message_id}
            state.execute("INSERT INTO native_sends(message_id,payload_hash,status,result,updated) VALUES(?,?,'sending',NULL,?)",(message_id,payload_hash,time.time()))
        # Persist intent before touching the radio stack. A crash leaves an explicit
        # unresolved record, preventing a blind retransmission on retry.
        result=self._send_transport(destination_hash,payload,message_id)
        with sqlite3.connect(self.state_path,timeout=10) as state:
            state.execute("UPDATE native_sends SET status=?,result=?,updated=? WHERE message_id=?",(result.get("status","unknown"),json.dumps(result),time.time(),message_id))
        return result

    def _send_transport(self,destination_hash,payload,message_id):
        if destination_hash not in self.allowlist:raise PermissionError("destination not allowlisted")
        if not isinstance(payload,bytes) or not payload or len(payload)>self.max_payload:raise ValueError("Reticulum encrypted packet payload exceeds the runtime encrypted MDU")
        with self.lock:
            pair=self.links.get(destination_hash)
            link=pair[0] if pair and not pair[1].is_set() else None
        if link is None:link=self._open_link(destination_hash)
        packet=self.RNS.Packet(link,payload)
        receipt=packet.send()
        if receipt is False:return {"status":"failed","error":"Reticulum refused packet"}
        completed=threading.Event()
        receipt.set_delivery_callback(lambda r:completed.set())
        receipt.set_timeout_callback(lambda r:completed.set())
        receipt.set_timeout(self.receipt_timeout)
        if receipt.get_status() in (self.RNS.PacketReceipt.DELIVERED,self.RNS.PacketReceipt.FAILED,self.RNS.PacketReceipt.CULLED):completed.set()
        completed.wait(self.receipt_timeout+1)
        status=receipt.get_status()
        if status==self.RNS.PacketReceipt.DELIVERED:state="delivered"
        elif status in (self.RNS.PacketReceipt.FAILED,self.RNS.PacketReceipt.CULLED):state="failed"
        else:state="custody"
        rtt=receipt.get_rtt()
        route={"destination_id":destination_hash,"next_hop_id":"reticulum-route:"+destination_hash,
          "transport":"reticulum-rnode","latency_ms":int(rtt*1000) if rtt is not None else 0}
        if state=="custody":
            if not message_id:raise ValueError("message_id required for asynchronous delivery receipt")
            with self.lock:self.pending_receipts[message_id]={"receipt":receipt,"route_observation":route}
        return {"status":state,"route_observation":route,"message_id":message_id}

    def completed_delivery_receipts(self):
        with self.lock:
            for mid,item in list(self.pending_receipts.items()):
                status=item["receipt"].get_status()
                if status==self.RNS.PacketReceipt.DELIVERED:
                    route=dict(item["route_observation"]);rtt=item["receipt"].get_rtt();route["latency_ms"]=int(rtt*1000) if rtt is not None else 0
                    final={"message_id":mid,"status":"delivered","route_observation":route}
                    self.completed_receipts.append(final)
                    with sqlite3.connect(self.state_path,timeout=10) as state:state.execute("UPDATE native_sends SET status='delivered',result=?,updated=? WHERE message_id=?",(json.dumps(final),time.time(),mid))
                    del self.pending_receipts[mid]
                elif status in (self.RNS.PacketReceipt.FAILED,self.RNS.PacketReceipt.CULLED):
                    final={"message_id":mid,"status":"failed","route_observation":item["route_observation"]}
                    self.completed_receipts.append(final)
                    with sqlite3.connect(self.state_path,timeout=10) as state:state.execute("UPDATE native_sends SET status='failed',result=?,updated=? WHERE message_id=?",(json.dumps(final),time.time(),mid))
                    del self.pending_receipts[mid]
            return list(self.completed_receipts)
    def ack_delivery_receipt(self,message_id):
        with self.lock:self.completed_receipts=[r for r in self.completed_receipts if r["message_id"]!=message_id]
    def receive_events(self):
        with self.lock:
            events=self.inbound[:];self.inbound.clear()
        return events

class Handler(BaseHTTPRequestHandler):
    adapter=None
    token=None
    def log_message(self,fmt,*args):print("Reticulum adapter: "+fmt%args,flush=True)
    def reply(self,code,obj):
        b=json.dumps(obj).encode();self.send_response(code);self.send_header("Content-Type","application/json");self.send_header("Content-Length",str(len(b)));self.end_headers();self.wfile.write(b)
    def do_GET(self):
        if self.path=="/health":return self.reply(200,{"ok":True,"adapter":"reticulum-rnode"})
        self.reply(404,{"error":"not found"})
    def do_POST(self):
        if self.path!="/api/v1/send":return self.reply(404,{"error":"not found"})
        supplied=self.headers.get("Authorization","")
        if not self.token or not hmac.compare_digest(supplied,"Bearer "+self.token):return self.reply(401,{"error":"native adapter token required"})
        try:
            n=int(self.headers.get("Content-Length","0"))
            if n<1 or n>8192:return self.reply(413,{"error":"request too large"})
            data=json.loads(self.rfile.read(n))
            dest=str(data.get("destination_id",""))
            expires=float(data.get("expires_at",0))
            if expires and expires<time.time():return self.reply(410,{"error":"message expired"})
            if data.get("channel_id")!=self.adapter.channel_id:return self.reply(403,{"error":"channel_id is not mapped to this Reticulum destination aspect"})
            message_id=str(data.get("message_id",""))
            if not message_id:return self.reply(400,{"error":"message_id required"})
            result=self.adapter.send(dest,str(data.get("payload","")).encode("utf-8"),message_id)
            return self.reply(200,result)
        except PermissionError as e:return self.reply(403,{"error":str(e)})
        except TimeoutError as e:return self.reply(504,{"error":str(e)})
        except Exception as e:return self.reply(400,{"error":str(e)})

def publish_inbound_events(adapter):
    collector=os.environ["RLINK_COLLECTOR_URL"].rstrip("/")
    gateway_id=os.environ["RLINK_GATEWAY_ID"]
    gateway_token=os.environ["RLINK_GATEWAY_TOKEN"]
    gateway_meta=json.loads(os.environ["RLINK_GATEWAY_META"])
    pending=[]
    while True:
        pending.extend(adapter.receive_events())
        if len(pending)>500:pending=pending[-500:]
        if pending:
            events=[];observations=[]
            for item in pending:
                payload=item["payload"];observed=datetime.fromtimestamp(item["received_at"],timezone.utc).isoformat()
                event_id=hashlib.sha256(item["source_id"].encode()+payload+observed.encode()).hexdigest()[:32]
                events.append({"event_id":event_id,"transport":"reticulum-rnode","gateway_id":gateway_id,"node_id":item["source_id"],
                    "channel_id":adapter.channel_id,"channel_label":adapter.channel_id,"preset":"RETICULUM_LINK","direction":"rx",
                    "observed_at":observed,"payload_bytes":len(payload),"delivery_state":"observed","rssi_dbm":item.get("rssi_dbm"),
                    "snr_db":item.get("snr_db"),"message_kind":"reticulum-packet","privacy_class":"redacted","payload_preview":None})
                if item.get("rssi_dbm") is not None or item.get("snr_db") is not None:
                    observations.append({"transport":"reticulum-rnode","channel_id":adapter.channel_id,"channel_label":adapter.channel_id,
                        "preset":"RETICULUM_LINK","observed_at":observed,"rssi_dbm":item.get("rssi_dbm"),"snr_db":item.get("snr_db"),
                        "airtime_us":0,"source":"RNS Packet.get_rssi/get_snr","confidence_permille":900})
            nodes=[{"node_id":h,"label":h[:12],"send_enabled":True,"receive_enabled":True} for h in sorted(adapter.allowlist)]
            channels=[{"channel_id":adapter.channel_id,"channel_label":adapter.channel_id,"preset":"RETICULUM_LINK","send_enabled":bool(gateway_meta.get("send_enabled",False))}]
            body={"gateway":dict({"gateway_id":gateway_id,"authorized":True,"transport":"reticulum-rnode"},**gateway_meta),
                  "nodes":nodes,"channels":channels,"events":events,"observations":observations}
            try:
                data=json.dumps(body).encode()
                req=urllib.request.Request(collector+"/api/v1/gateways/"+gateway_id+"/events",data=data,
                    headers={"Authorization":"Bearer "+gateway_token,"Content-Type":"application/json"},method="POST")
                with urllib.request.urlopen(req,timeout=8) as response:response.read()
                pending.clear()
            except (urllib.error.URLError,TimeoutError,ValueError):
                pass
        for receipt in adapter.completed_delivery_receipts():
            try:
                data=json.dumps(receipt).encode()
                req=urllib.request.Request(collector+"/api/v1/gateways/"+gateway_id+"/receipts",data=data,
                    headers={"Authorization":"Bearer "+gateway_token,"Content-Type":"application/json"},method="POST")
                with urllib.request.urlopen(req,timeout=8) as response:response.read()
                adapter.ack_delivery_receipt(receipt["message_id"])
            except (urllib.error.URLError,TimeoutError,ValueError):
                pass
        time.sleep(1)

def main():
    adapter=ReticulumAdapter()
    Handler.adapter=adapter;Handler.token=os.environ["RLINK_NATIVE_ADAPTER_TOKEN"]
    threading.Thread(target=publish_inbound_events,args=(adapter,),daemon=True).start()
    bind=os.environ.get("RLINK_NATIVE_ADAPTER_BIND","127.0.0.1");port=int(os.environ.get("RLINK_NATIVE_ADAPTER_PORT","8790"))
    print("R-LINK Reticulum adapter on %s:%d (local shared instance)"%(bind,port),flush=True)
    ThreadingHTTPServer((bind,port),Handler).serve_forever()
if __name__=="__main__":main()
