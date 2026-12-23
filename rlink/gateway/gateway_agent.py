"""Outbox relay for a gateway host. All actual radio I/O stays in its native adapter."""
import json, os, time, urllib.request, urllib.error

class GatewayAgent:
    def __init__(self,collector_url=None,gateway_id=None,gateway_token=None,native_url=None,native_token=None):
        self.collector=(collector_url or os.environ["RLINK_COLLECTOR_URL"]).rstrip("/")
        self.gateway_id=gateway_id or os.environ["RLINK_GATEWAY_ID"]
        self.gateway_token=gateway_token or os.environ["RLINK_GATEWAY_TOKEN"]
        self.native=(native_url or os.environ["RLINK_NATIVE_ADAPTER_URL"]).rstrip("/")
        self.native_token=native_token or os.environ["RLINK_NATIVE_ADAPTER_TOKEN"]
    def request_json(self,url,method="GET",body=None,token=None):
        data=json.dumps(body).encode() if body is not None else None
        req=urllib.request.Request(url,data=data,headers={"Authorization":"Bearer "+token,"Content-Type":"application/json"},method=method)
        with urllib.request.urlopen(req,timeout=8) as response:return json.loads(response.read() or b"{}")
    def process(self,message):
        request={"message_id":message["message_id"],"destination_id":message["destination_id"],
          "channel_id":message["channel_id"],"payload":message["payload"],"expires_at":message["expires_at"],
          "idempotency_key":message["message_id"],"receipt_callback":self.collector+"/api/v1/gateways/"+self.gateway_id+"/receipts"}
        try:result=self.request_json(self.native+"/api/v1/send","POST",request,self.native_token)
        except (urllib.error.URLError,TimeoutError,ValueError):return "retry"
        status=result.get("status")
        if status not in ("custody","delivered","failed","rejected"):return "retry"
        receipt={"message_id":message["message_id"],"status":status}
        if result.get("route_observation"):receipt["route_observation"]=result["route_observation"]
        try:self.request_json(self.collector+"/api/v1/gateways/"+self.gateway_id+"/receipts","POST",receipt,self.gateway_token)
        except (urllib.error.URLError,TimeoutError,ValueError):return "retry"
        return status
    def poll_once(self):
        out=self.request_json(self.collector+"/api/v1/gateways/"+self.gateway_id+"/outbox",token=self.gateway_token)
        results=[]
        for message in out.get("messages",[]):results.append((message["message_id"],self.process(message)))
        return results
    def run_forever(self,interval=2):
        while True:
            try:self.poll_once()
            except (urllib.error.URLError,TimeoutError,ValueError):pass
            time.sleep(interval)

if __name__=="__main__":
    GatewayAgent().run_forever(float(os.environ.get("RLINK_POLL_INTERVAL","2")))
