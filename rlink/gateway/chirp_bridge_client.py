"""Bridge R-LINK gateway events to the existing Chirp Bridge blob API.
The Chirp daemon's device token is gateway-side only; never embed it in the browser.
"""
import hashlib, json, os, re, time, urllib.request, urllib.error

class ChirpBridgeClient:
    def __init__(self, blob_base=None, device_token=None, collector_base=None, gateway_id=None, gateway_token=None, gateway_meta=None):
        self.blob_base=(blob_base or os.environ["CHIRP_BLOB_API"]).rstrip("/")
        self.device_token=device_token or os.environ["CHIRP_DEVICE_TOKEN"]
        self.collector_base=(collector_base or os.environ["RLINK_COLLECTOR_URL"]).rstrip("/")
        self.gateway_id=gateway_id or os.environ["RLINK_GATEWAY_ID"]
        self.gateway_token=gateway_token or os.environ["RLINK_GATEWAY_TOKEN"]
        self.gateway_meta=gateway_meta or json.loads(os.environ.get("RLINK_GATEWAY_META","{}"))
        if self.gateway_meta.get("transport") not in ("meshtastic","meshcore","reticulum-rnode","ham-kiss"):
            raise ValueError("RLINK_GATEWAY_META must declare a supported native transport")
    def _request(self,url,method="GET",body=None,content_type="application/octet-stream",token=None):
        data=body if isinstance(body,bytes) else (json.dumps(body).encode() if body is not None else None)
        headers={"Authorization":"Bearer "+(token or self.device_token),"Content-Type":content_type}
        req=urllib.request.Request(url,data=data,headers=headers,method=method)
        with urllib.request.urlopen(req,timeout=10) as response:return response.status,response.read()
    @staticmethod
    def _hash(value):
        if not re.fullmatch(r"[0-9a-fA-F]{16}",value):raise ValueError("Chirp Bridge blob IDs must be 16 hexadecimal characters")
        return value.lower()
    def put_blob(self,content_hash,content):
        h=self._hash(content_hash)
        if len(content)>20*1024*1024:raise ValueError("blob exceeds Chirp Bridge daemon's 20 MiB limit")
        status,_=self._request(self.blob_base+"/api/blobs/"+h,"PUT",content,token=self.device_token)
        return status
    def get_blob(self,content_hash):
        h=self._hash(content_hash)
        _,body=self._request(self.blob_base+"/api/blobs/"+h,"GET",token=self.device_token)
        return body
    def publish_event(self,event_kind,payload):
        now=time.time()
        event={"event_id":hashlib.sha256(event_kind.encode()+payload+str(now).encode()).hexdigest()[:32],
          "transport":self.gateway_meta["transport"],
          "node_id":"chirp-local-daemon","channel_id":"chirp-local","channel_label":"Chirp local",
          "preset":"local-ipc","direction":"forward","observed_at":time.strftime("%Y-%m-%dT%H:%M:%SZ",time.gmtime(now)),
          "payload_bytes":len(payload),"delivery_state":"observed","message_kind":event_kind,
          "privacy_class":"redacted","payload_preview":None}
        body={"gateway":dict({"gateway_id":self.gateway_id,"authorized":True},**self.gateway_meta),
              "channels":[{"channel_id":"chirp-local","channel_label":"Chirp local","preset":"local-ipc"}],
              "events":[event]}
        _,response=self._request(self.collector_base+"/api/v1/gateways/"+self.gateway_id+"/events","POST",body,"application/json",self.gateway_token)
        return json.loads(response).get("accepted",0)
