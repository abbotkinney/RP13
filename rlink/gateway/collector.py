#!/usr/bin/env python3
"""Dependency-free R-LINK gateway collector. No radio drivers; gateways own all transports."""
import hashlib, hmac, json, os, sqlite3, time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse, parse_qs, unquote
from pathlib import Path

DB=os.environ.get("RLINK_DB_PATH","/data/rlink.sqlite3")
BIND=os.environ.get("RLINK_BIND","127.0.0.1")
PORT=int(os.environ.get("RLINK_PORT","8787"))
MAX_BODY=256*1024
def token_map():
    try:return json.loads(os.environ.get("RLINK_GATEWAY_TOKEN_SHA256","{}"))
    except json.JSONDecodeError:return {}
def digest(value):return hashlib.sha256(value.encode()).hexdigest()
def auth(handler,expected):
    supplied=handler.headers.get("Authorization","")
    token=supplied[7:] if supplied.startswith("Bearer ") else ""
    return bool(token and expected and hmac.compare_digest(digest(token),expected))
def db():
    Path(DB).parent.mkdir(parents=True,exist_ok=True)
    c=sqlite3.connect(DB,timeout=10);c.row_factory=sqlite3.Row
    c.executescript("""
    PRAGMA journal_mode=WAL;
    CREATE TABLE IF NOT EXISTS gateways(gateway_id TEXT PRIMARY KEY, data TEXT NOT NULL, updated REAL NOT NULL);
    CREATE TABLE IF NOT EXISTS nodes(node_id TEXT NOT NULL,gateway_id TEXT NOT NULL,data TEXT NOT NULL,updated REAL NOT NULL,PRIMARY KEY(node_id,gateway_id));
    CREATE TABLE IF NOT EXISTS channels(channel_id TEXT NOT NULL,gateway_id TEXT NOT NULL,data TEXT NOT NULL,updated REAL NOT NULL,PRIMARY KEY(channel_id,gateway_id));
    CREATE TABLE IF NOT EXISTS events(id INTEGER PRIMARY KEY AUTOINCREMENT,event_id TEXT UNIQUE NOT NULL,gateway_id TEXT NOT NULL,data TEXT NOT NULL,observed REAL NOT NULL);
    CREATE INDEX IF NOT EXISTS events_observed ON events(observed);
    CREATE TABLE IF NOT EXISTS outbox(message_id TEXT PRIMARY KEY,client_nonce TEXT UNIQUE,gateway_id TEXT NOT NULL,destination_id TEXT NOT NULL,channel_id TEXT NOT NULL,payload TEXT NOT NULL,status TEXT NOT NULL,created REAL NOT NULL,expires REAL NOT NULL,receipt TEXT);\n    CREATE TABLE IF NOT EXISTS routes(destination_id TEXT NOT NULL,next_hop_id TEXT NOT NULL,transport TEXT NOT NULL,successes INTEGER NOT NULL DEFAULT 0,failures INTEGER NOT NULL DEFAULT 0,last_observed REAL NOT NULL,latency_ms INTEGER NOT NULL DEFAULT 0,hops INTEGER NOT NULL DEFAULT 0,rssi_dbm INTEGER,snr_db REAL,revoked INTEGER NOT NULL DEFAULT 0,PRIMARY KEY(destination_id,next_hop_id,transport));
    CREATE TABLE IF NOT EXISTS spectrum_observations(id INTEGER PRIMARY KEY AUTOINCREMENT,gateway_id TEXT NOT NULL,data TEXT NOT NULL,observed REAL NOT NULL);
    CREATE TABLE IF NOT EXISTS subscriptions(subscription_id TEXT PRIMARY KEY,client_id TEXT NOT NULL,channel_id TEXT NOT NULL,expires REAL NOT NULL);
    """)
    ttl=max(60,int(os.environ.get("RLINK_INVENTORY_TTL_SECONDS","300")))
    now=time.time()
    c.execute("DELETE FROM nodes WHERE updated<?",(now-ttl,))
    c.execute("DELETE FROM channels WHERE updated<?",(now-ttl,))
    c.execute("DELETE FROM subscriptions WHERE expires<?",(now,))
    c.execute("UPDATE outbox SET status='expired',receipt='{\"status\":\"expired\",\"reason\":\"ttl_elapsed\"}' WHERE status='queued' AND expires<=?",(now,))
    c.execute("DELETE FROM spectrum_observations WHERE observed<?",(now-86400,))
    c.commit()
    return c
def _string(value,name,limit,required=False):
    if not isinstance(value,str) or (required and not value) or len(value)>limit:
        raise ValueError("%s must be a non-empty string of at most %d characters"%(name,limit))

def _number(value,name,minimum=None,maximum=None,integer=False,nullable=True):
    if value is None and nullable:return None
    if isinstance(value,bool) or not isinstance(value,(int,float)) or (integer and not isinstance(value,int)):
        raise ValueError("%s has invalid numeric type"%name)
    if (minimum is not None and value<minimum) or (maximum is not None and value>maximum):
        raise ValueError("%s out of range"%name)
    return value

def _timestamp(value,name):
    _string(value,name,40,True)
    try:time.strptime(value[:19],"%Y-%m-%dT%H:%M:%S")
    except ValueError:raise ValueError("%s must be an ISO timestamp"%name)

def clean_event(e,gid):
    if not isinstance(e,dict):raise ValueError("event must be an object")
    required=("event_id","transport","node_id","channel_id","direction","observed_at","payload_bytes","delivery_state")
    if any(k not in e for k in required):raise ValueError("event missing required fields")
    x={k:v for k,v in e.items() if k in {"event_id","transport","node_id","destination_id","channel_id","channel_label","preset","direction","observed_at","payload_bytes","delivery_state","rssi_dbm","snr_db","hop_count","message_kind","privacy_class","payload_preview"}}
    for k,limit in (("event_id",96),("node_id",96),("channel_id",96)):_string(x.get(k),k,limit,True)
    for k,limit in (("destination_id",96),("channel_label",64),("preset",64),("message_kind",32)):
        if x.get(k) is not None:_string(x[k],k,limit)
    if x.get("transport") not in ("meshtastic","meshcore","reticulum-rnode","ham-kiss","wireguard-gateway"):raise ValueError("unsupported transport")
    if x.get("direction") not in ("rx","tx","forward","receipt"):raise ValueError("invalid direction")
    if x.get("delivery_state") not in ("observed","queued","custody","delivered","failed","expired","rejected"):raise ValueError("invalid delivery_state")
    _timestamp(x.get("observed_at"),"observed_at")
    _number(x.get("payload_bytes"),"payload_bytes",0,65535,True,False)
    _number(x.get("rssi_dbm"),"rssi_dbm",-200,50,True)
    _number(x.get("snr_db"),"snr_db",-100,100)
    _number(x.get("hop_count"),"hop_count",0,255,True)
    x["gateway_id"]=gid
    x["privacy_class"]=x.get("privacy_class","redacted")
    if x["privacy_class"] not in ("public","community","private","redacted"):raise ValueError("invalid privacy_class")
    if x["privacy_class"] in ("private","redacted"):x["payload_preview"]=None
    if x.get("payload_preview") is not None:_string(x["payload_preview"],"payload_preview",180)
    return x

def clean_observation(raw,gid):
    if not isinstance(raw,dict):raise ValueError("observation must be an object")
    if raw.get("transport") not in ("meshtastic","meshcore","reticulum-rnode","ham-kiss"):raise ValueError("unsupported observation transport")
    _string(raw.get("channel_id"),"channel_id",96,True)
    _string(raw.get("source"),"source",96,True)
    _timestamp(raw.get("observed_at"),"observed_at")
    o={k:raw.get(k) for k in ("transport","channel_id","channel_label","preset","observed_at","source")}
    if o.get("channel_label") is not None:_string(o["channel_label"],"channel_label",64)
    if o.get("preset") is not None:_string(o["preset"],"preset",64)
    o["rssi_dbm"]=_number(raw.get("rssi_dbm"),"rssi_dbm",-200,50,True)
    o["snr_db"]=_number(raw.get("snr_db"),"snr_db",-100,100)
    o["airtime_us"]=_number(raw.get("airtime_us"),"airtime_us",0,2**53-1,True,False)
    o["confidence_permille"]=_number(raw.get("confidence_permille"),"confidence_permille",0,1000,True,False)
    o["gateway_id"]=gid
    return o
class Handler(BaseHTTPRequestHandler):
    server_version="RLinkCollector/1"
    def log_message(self,fmt,*args):print("%s - %s"%(self.address_string(),fmt%args),flush=True)
    def send_json(self,code,obj):
        b=json.dumps(obj,separators=(",",":")).encode();self.send_response(code);self.send_header("Content-Type","application/json");self.send_header("Content-Length",str(len(b)));self.send_header("Cache-Control","no-store");self.end_headers();self.wfile.write(b)
    def body(self):
        n=int(self.headers.get("Content-Length","0"))
        if n<0 or n>MAX_BODY:raise ValueError("body limit exceeded")
        return json.loads(self.rfile.read(n) or b"{}")
    def gateway_auth(self,gid):return auth(self,token_map().get(gid,""))
    def do_GET(self):
        p=urlparse(self.path);path=p.path
        if path=="/health":return self.send_json(200,{"ok":True,"service":"rlink-collector"})
        if path=="/":
            target=Path(__file__).resolve().parent/"www"/"index.html"
            if not target.exists():return self.send_json(404,{"error":"dashboard asset missing"})
            b=target.read_bytes();self.send_response(200);self.send_header("Content-Type","text/html; charset=utf-8");self.send_header("Content-Length",str(len(b)));self.send_header("Cache-Control","no-store");self.end_headers();self.wfile.write(b);return
        if path=="/api/v1/snapshot":return self.public_snapshot()
        if path=="/api/v1/operator/snapshot":
            if not auth(self,os.environ.get("RLINK_ROOM_TOKEN_SHA256","")):return self.send_json(401,{"error":"operator authorization required"})
            return self.snapshot()
        if path=="/api/v1/events":return self.sse()
        if path in ("/api/v1/gateways","/api/v1/nodes","/api/v1/channels"):
            if not auth(self,os.environ.get("RLINK_ROOM_TOKEN_SHA256","")):return self.send_json(401,{"error":"operator authorization required"})
            return self.list_table(path.rsplit("/",1)[-1])
        parts=path.strip("/").split("/")
        if len(parts)==5 and parts[:3]==["api","v1","gateways"] and parts[4]=="outbox":
            gid=unquote(parts[3])
            if not self.gateway_auth(gid):return self.send_json(401,{"error":"gateway authentication required"})
            c=db();rows=c.execute("SELECT * FROM outbox WHERE gateway_id=? AND status='queued' AND expires>? ORDER BY created LIMIT 64",(gid,time.time())).fetchall()
            return self.send_json(200,{"messages":[dict(message_id=r["message_id"],destination_id=r["destination_id"],channel_id=r["channel_id"],payload=r["payload"],expires_at=r["expires"]) for r in rows]})
        return self.send_json(404,{"error":"not found"})
    def list_table(self,table):
        c=db()
        if table=="gateways":rows=c.execute("SELECT data FROM gateways").fetchall()
        elif table=="nodes":rows=c.execute("SELECT data FROM nodes").fetchall()
        else:rows=c.execute("SELECT data FROM channels").fetchall()
        return self.send_json(200,{"items":[json.loads(r["data"]) for r in rows]})
    def public_snapshot(self):
        now=time.time();c=db()
        gateways=c.execute("SELECT COUNT(*) n FROM gateways WHERE updated>?",(now-90,)).fetchone()["n"]
        traffic=c.execute("SELECT COUNT(*) n,COALESCE(SUM(json_extract(data,'$.payload_bytes')),0) b FROM events WHERE observed>=?",(now-60,)).fetchone()
        channels=c.execute("SELECT COUNT(DISTINCT json_extract(data,'$.channel_id')) n FROM events WHERE observed>=?",(now-60,)).fetchone()["n"]
        transports=[r[0] for r in c.execute("SELECT DISTINCT json_extract(data,'$.transport') FROM events WHERE observed>=?",(now-3600,))]
        return self.send_json(200,{"generated_at":time.strftime("%Y-%m-%dT%H:%M:%SZ",time.gmtime(now)),"gateways_online":gateways,"messages_1m":traffic["n"],"bytes_1m":traffic["b"],"active_channels_1m":channels,"transports_observed":transports,"privacy":"aggregate-only"})
    def snapshot(self):
        now=time.time();c=db()
        gateways=[json.loads(r["data"]) for r in c.execute("SELECT data FROM gateways")]
        nodes=[json.loads(r["data"]) for r in c.execute("SELECT data FROM nodes")]
        events=[json.loads(r["data"]) for r in c.execute("SELECT data FROM events ORDER BY observed DESC LIMIT 100")]
        def totals(window):
            row=c.execute("SELECT COUNT(*) n,COALESCE(SUM(json_extract(data,'$.payload_bytes')),0) b FROM events WHERE observed>=?",(now-window,)).fetchone()
            return {"messages":row["n"],"bytes":row["b"]}
        channels={}
        presets={}
        for row in c.execute("SELECT data FROM channels"):
            ch=json.loads(row["data"]);key=(ch.get("transport","unknown"),str(ch["channel_id"]),ch.get("preset",""))
            channels.setdefault(key,{"transport":key[0],"channel_id":key[1],"channel_label":ch.get("channel_label",key[1]),"preset":key[2],"messages_1m":0,"bytes_1m":0,"gateway_id":ch.get("gateway_id"),"send_enabled":bool(ch.get("send_enabled",False))})
        for r in c.execute("SELECT data,observed FROM events WHERE observed>=?",(now-60,)):
            e=json.loads(r["data"]);key=(e["transport"],e["channel_id"],e.get("preset",""))
            a=channels.setdefault(key,{"transport":key[0],"channel_id":key[1],"channel_label":e.get("channel_label",key[1]),"preset":key[2],"messages_1m":0,"bytes_1m":0})
            a["messages_1m"]+=1;a["bytes_1m"]+=int(e.get("payload_bytes",0))
            pk=(key[0],key[2]);q=presets.setdefault(pk,{"transport":pk[0],"preset":pk[1],"messages_1m":0,"bytes_1m":0});q["messages_1m"]+=1;q["bytes_1m"]+=int(e.get("payload_bytes",0))
        routes=[dict(destination_id=r["destination_id"],next_hop_id=r["next_hop_id"],transport=r["transport"],successes=r["successes"],failures=r["failures"],loss_ppm=int(r["failures"]*1000000/max(1,r["successes"]+r["failures"])),last_observed_at=time.strftime("%Y-%m-%dT%H:%M:%SZ",time.gmtime(r["last_observed"])),latency_ms=r["latency_ms"],hops=r["hops"],rssi_dbm=r["rssi_dbm"],snr_db=r["snr_db"]) for r in c.execute("SELECT * FROM routes WHERE revoked=0 AND last_observed>? ORDER BY last_observed DESC LIMIT 200",(now-120,))]
        spectrum=[json.loads(r["data"]) for r in c.execute("SELECT data FROM spectrum_observations WHERE observed>? ORDER BY observed DESC LIMIT 100",(now-3600,))]
        for g in gateways:
            g["online"]=now-float(g.get("updated_epoch",now))<90
        return self.send_json(200,{"generated_at":time.strftime("%Y-%m-%dT%H:%M:%SZ",time.gmtime(now)),"gateways":gateways,"nodes":nodes,"channels":sorted(channels.values(),key=lambda x:(-x["messages_1m"],-x["bytes_1m"],x["channel_id"])),"presets":sorted(presets.values(),key=lambda x:(-x["messages_1m"],-x["bytes_1m"])),"traffic_1m":totals(60),"traffic_5m":totals(300),"traffic_60m":totals(3600),"recent_events":events,"routes":routes,"spectrum_observations":spectrum})
    def sse(self):
        query=parse_qs(urlparse(self.path).query)
        channel=query.get("channel",[""])[0];subscription=query.get("subscription",[""])[0]
        if channel:
            c=db();row=c.execute("SELECT 1 FROM subscriptions WHERE subscription_id=? AND channel_id=? AND expires>?",(subscription,channel,time.time())).fetchone()
            if not row:return self.send_json(401,{"error":"valid channel subscription required"})
            privacy=" AND json_extract(data,'$.privacy_class') IN ('public','community','redacted')"
        else:privacy=" AND json_extract(data,'$.privacy_class')='public'"
        self.send_response(200);self.send_header("Content-Type","text/event-stream");self.send_header("Cache-Control","no-cache");self.send_header("Connection","keep-alive");self.end_headers()
        last=int(query.get("after",["0"])[0])
        try:
            deadline=time.time()+25
            while time.time()<deadline:
                c=db()
                if channel:rows=c.execute("SELECT id,data FROM events WHERE id>? AND json_extract(data,'$.channel_id')=?"+privacy+" ORDER BY id LIMIT 100",(last,channel)).fetchall()
                else:rows=c.execute("SELECT id,data FROM events WHERE id>?"+privacy+" ORDER BY id LIMIT 100",(last,)).fetchall()
                for r in rows:
                    last=r["id"];event=json.loads(r["data"])
                    if not channel:event={k:event.get(k) for k in ("transport","channel_id","channel_label","preset","direction","observed_at","payload_bytes","delivery_state","privacy_class")}
                    payload=json.dumps({"type":"traffic","event":event},separators=(",",":"))
                    self.wfile.write(("id: %d\\ndata: %s\\n\\n"%(last,payload)).encode());self.wfile.flush()
                if not rows:self.wfile.write(b": keepalive\\n\\n");self.wfile.flush()
                time.sleep(1)
        except (BrokenPipeError,ConnectionResetError):pass

    def do_POST(self):
        p=urlparse(self.path);parts=p.path.strip("/").split("/")
        try:data=self.body()
        except Exception as e:return self.send_json(400,{"error":str(e)})
        if p.path=="/api/v1/messages":return self.submit_message(data)
        if len(parts)==5 and parts[:3]==["api","v1","gateways"] and parts[4]=="events":
            gid=unquote(parts[3])
            if not self.gateway_auth(gid):return self.send_json(401,{"error":"gateway authentication required"})
            return self.ingest(gid,data)
        if len(parts)==5 and parts[:3]==["api","v1","gateways"] and parts[4]=="routes-revoke":
            gid=unquote(parts[3])
            if not self.gateway_auth(gid):return self.send_json(401,{"error":"gateway authentication required"})
            c=db();c.execute("UPDATE routes SET revoked=1 WHERE destination_id=? AND next_hop_id=? AND transport=?",(str(data.get("destination_id","")),str(data.get("next_hop_id","")),str(data.get("transport",""))));c.commit()
            return self.send_json(202,{"revoked":True})
        if len(parts)==5 and parts[:3]==["api","v1","gateways"] and parts[4]=="receipts":
            gid=unquote(parts[3])
            if not self.gateway_auth(gid):return self.send_json(401,{"error":"gateway authentication required"})
            return self.receipts(gid,data)
        if len(parts)==5 and parts[:3]==["api","v1","channels"] and parts[4]=="join":
            if not auth(self,os.environ.get("RLINK_ROOM_TOKEN_SHA256","")):return self.send_json(401,{"error":"member authorization required"})
            channel=unquote(parts[3]);client=str(data.get("client_id",""))
            if not client or len(client)>96:return self.send_json(400,{"error":"client_id required"})
            c=db()
            if not c.execute("SELECT 1 FROM channels WHERE channel_id=? LIMIT 1",(channel,)).fetchone():return self.send_json(404,{"error":"channel not found"})
            expires=time.time()+3600
            signing_key=os.environ.get("RLINK_ROOM_TOKEN_SHA256","").encode()
            sub=hmac.new(signing_key,(client+"|"+channel+"|"+str(expires)).encode(),hashlib.sha256).hexdigest()
            c.execute("INSERT OR REPLACE INTO subscriptions VALUES(?,?,?,?)",(sub,client,channel,expires));c.commit()
            return self.send_json(202,{"joined":True,"channel_id":channel,"subscription":sub,"expires_at":expires,"note":"Gateway feed subscription only; no RF transmission."})
        return self.send_json(404,{"error":"not found"})
    def ingest(self,gid,data):
        c=db();now=time.time();gateway=data.get("gateway",{"gateway_id":gid,"authorized":True})
        if gateway.get("gateway_id")!=gid:return self.send_json(400,{"error":"gateway_id mismatch"})
        gateway["gateway_id"]=gid;gateway["authorized"]=True;gateway["updated_epoch"]=now
        gateway.setdefault("endpoint_id",gid);gateway["last_seen"]=time.strftime("%Y-%m-%dT%H:%M:%SZ",time.gmtime(now))
        gateway.setdefault("overlay","local");gateway.setdefault("receive_enabled",True);gateway.setdefault("send_enabled",False);gateway.setdefault("capabilities",["receive"])
        if gateway.get("transport") not in ("meshtastic","meshcore","reticulum-rnode","ham-kiss"):return self.send_json(400,{"error":"gateway transport must be explicitly declared"})
        c.execute("INSERT OR REPLACE INTO gateways VALUES(?,?,?)",(gid,json.dumps(gateway),now))
        nodes=data.get("nodes",[]);channels=data.get("channels",[])
        if not isinstance(nodes,list) or not isinstance(channels,list):c.rollback();return self.send_json(400,{"error":"nodes and channels must be arrays"})
        # Each gateway report is a complete inventory snapshot.
        c.execute("DELETE FROM nodes WHERE gateway_id=?",(gid,))
        c.execute("DELETE FROM channels WHERE gateway_id=?",(gid,))
        for n in nodes:
            if not isinstance(n,dict) or not n.get("node_id") or len(str(n["node_id"]))>96:c.rollback();return self.send_json(400,{"error":"each node requires a node_id of at most 96 characters"})
            n=dict(n);n["gateway_id"]=gid;n["transport"]=gateway["transport"];n["overlay"]=gateway.get("overlay","local");n["gateway_label"]=gateway.get("label",gid);n["locality"]=gateway.get("locality","");n["last_seen"]=time.strftime("%Y-%m-%dT%H:%M:%SZ",time.gmtime(now))
            c.execute("INSERT OR REPLACE INTO nodes VALUES(?,?,?,?)",(str(n["node_id"]),gid,json.dumps(n),now))
        for ch in channels:
            if not isinstance(ch,dict) or not ch.get("channel_id") or len(str(ch["channel_id"]))>96:c.rollback();return self.send_json(400,{"error":"each channel requires a channel_id of at most 96 characters"})
            ch=dict(ch);ch["gateway_id"]=gid;ch["transport"]=gateway["transport"]
            c.execute("INSERT OR REPLACE INTO channels VALUES(?,?,?,?)",(str(ch["channel_id"]),gid,json.dumps(ch),now))
        inserted=0
        try:
            for raw in data.get("events",[]):
                e=clean_event(raw,gid);c.execute("INSERT OR IGNORE INTO events(event_id,gateway_id,data,observed) VALUES(?,?,?,?)",(e["event_id"],gid,json.dumps(e),now));inserted+=c.execute("SELECT changes()").fetchone()[0]
        except Exception as e:c.rollback();return self.send_json(400,{"error":str(e)})
        try:
            for raw in data.get("observations",[]):
                o=clean_observation(raw,gid)
                c.execute("INSERT INTO spectrum_observations(gateway_id,data,observed) VALUES(?,?,?)",(gid,json.dumps(o),now))
        except (ValueError,TypeError) as e:
            c.rollback();return self.send_json(400,{"error":str(e)})
        c.commit();return self.send_json(202,{"accepted":inserted,"observations":len(data.get("observations",[])),"gateway_id":gid})
    def submit_message(self,d):
        expected=os.environ.get("RLINK_ROOM_TOKEN_SHA256","")
        if not auth(self,expected):return self.send_json(401,{"error":"room session authentication required"})
        gid=str(d.get("gateway_id",""));dest=str(d.get("destination_id",""));channel=str(d.get("channel_id",""));payload=str(d.get("payload",""))
        if not all([gid,dest,channel,payload]) or len(payload.encode())>180:return self.send_json(400,{"error":"gateway, destination, channel and <=180-byte payload required"})
        c=db()
        n=c.execute("SELECT data FROM nodes WHERE gateway_id=? AND node_id=?",(gid,dest)).fetchone()
        gateway_row=c.execute("SELECT data FROM gateways WHERE gateway_id=?",(gid,)).fetchone()
        chrow=c.execute("SELECT data FROM channels WHERE gateway_id=? AND channel_id=?",(gid,channel)).fetchone()
        if not gateway_row or not chrow:return self.send_json(404,{"error":"authorized gateway or channel not found"})
        gateway=json.loads(gateway_row["data"]);channel_data=json.loads(chrow["data"])
        if not gateway.get("authorized") or not gateway.get("send_enabled") or not channel_data.get("send_enabled"):return self.send_json(403,{"error":"gateway/channel is receive-only or not authorized"})
        if dest=="@channel":
            if gateway.get("transport") not in ("meshtastic","meshcore"):return self.send_json(403,{"error":"channel broadcast is unsupported on this transport"})
        else:
            if not n:return self.send_json(404,{"error":"authorized destination node not found"})
            node=json.loads(n["data"])
            if not node.get("send_enabled"):return self.send_json(403,{"error":"destination node is receive-only"})
        nonce=str(d.get("client_nonce",""))
        if not nonce or len(nonce)>96:return self.send_json(400,{"error":"client_nonce required (1..96 characters)"})
        existing=c.execute("SELECT message_id,status,payload,gateway_id,destination_id,channel_id FROM outbox WHERE client_nonce=?",(nonce,)).fetchone()
        if existing:
            if (existing["payload"],existing["gateway_id"],existing["destination_id"],existing["channel_id"])!=(payload,gid,dest,channel):return self.send_json(409,{"error":"client_nonce already used for a different request"})
            return self.send_json(202,{"message_id":existing["message_id"],"state":existing["status"],"idempotent_replay":True})
        mid="rlm-"+hashlib.sha256((gid+dest+channel+nonce).encode()).hexdigest()[:24]
        try:expires=min(float(d.get("expires_at_epoch",time.time()+120)),time.time()+300)
        except (TypeError,ValueError):return self.send_json(400,{"error":"invalid expires_at_epoch"})
        if expires<=time.time():return self.send_json(410,{"error":"message already expired"})
        try:c.execute("INSERT INTO outbox VALUES(?,?,?,?,?,?,?,?,?,NULL)",(mid,nonce or None,gid,dest,channel,payload,"queued",time.time(),expires));c.commit()
        except sqlite3.IntegrityError:
            row=c.execute("SELECT message_id,status FROM outbox WHERE client_nonce=?",(nonce,)).fetchone();return self.send_json(202,{"message_id":row["message_id"],"state":row["status"]})
        return self.send_json(202,{"message_id":mid,"state":"queued","note":"Gateway must re-authorize and submit through its native stack."})
    def receipts(self,gid,d):
        c=db();mid=str(d.get("message_id",""));status=str(d.get("status",""))
        if status not in ("custody","delivered","failed","expired","rejected"):return self.send_json(400,{"error":"invalid receipt status"})
        row=c.execute("SELECT message_id FROM outbox WHERE message_id=? AND gateway_id=?",(mid,gid)).fetchone()
        if not row:return self.send_json(404,{"error":"message not found"})
        current=c.execute("SELECT status FROM outbox WHERE message_id=?",(mid,)).fetchone()["status"]
        if current==status:return self.send_json(200,{"message_id":mid,"state":status,"idempotent_replay":True})
        if current in ("delivered","failed","expired","rejected"):
            return self.send_json(409,{"error":"terminal delivery state cannot be changed","current":current})
        c.execute("UPDATE outbox SET status=?,receipt=? WHERE message_id=?",(status,json.dumps(d),mid))
        ro=d.get("route_observation")
        if ro and status in ("delivered","failed"):
            dest=str(ro.get("destination_id", ""));nxt=str(ro.get("next_hop_id", ""));transport=str(ro.get("transport", ""))
            if dest and nxt and transport:
                success=1 if status=="delivered" else 0;failure=1 if status=="failed" else 0
                c.execute("""INSERT INTO routes(destination_id,next_hop_id,transport,successes,failures,last_observed,latency_ms,hops,rssi_dbm,snr_db)
                VALUES(?,?,?,?,?,?,?,?,?,?) ON CONFLICT(destination_id,next_hop_id,transport) DO UPDATE SET
                successes=successes+excluded.successes,failures=failures+excluded.failures,last_observed=excluded.last_observed,
                latency_ms=CASE WHEN excluded.latency_ms>0 THEN (latency_ms*3+excluded.latency_ms)/4 ELSE latency_ms END,
                hops=CASE WHEN excluded.hops>0 THEN excluded.hops ELSE hops END,
                rssi_dbm=COALESCE(excluded.rssi_dbm,rssi_dbm),snr_db=COALESCE(excluded.snr_db,snr_db)""",
                (dest,nxt,transport,success,failure,time.time(),int(ro.get("latency_ms",0)),int(ro.get("hops",0)),ro.get("rssi_dbm"),ro.get("snr_db")))
        c.commit()
        return self.send_json(202,{"message_id":mid,"state":status})
if __name__=="__main__":
    print("R-LINK collector listening on %s:%d"%(BIND,PORT),flush=True)
    ThreadingHTTPServer((BIND,PORT),Handler).serve_forever()
