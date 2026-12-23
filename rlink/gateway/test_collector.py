import hashlib, json, os, tempfile, threading, unittest, urllib.request, urllib.error, time
from http.server import ThreadingHTTPServer
from pathlib import Path
import collector

class CollectorApiTests(unittest.TestCase):
 @classmethod
 def setUpClass(cls):
  cls.tmp=tempfile.TemporaryDirectory()
  os.environ["RLINK_DB_PATH"]=str(Path(cls.tmp.name)/"test.sqlite3")
  collector.DB=os.environ["RLINK_DB_PATH"]
  os.environ["RLINK_GATEWAY_TOKEN_SHA256"]=json.dumps({"gw-a":hashlib.sha256(b"gateway-secret").hexdigest(),"gw-mc":hashlib.sha256(b"meshcore-secret").hexdigest()})
  os.environ["RLINK_ROOM_TOKEN_SHA256"]=hashlib.sha256(b"room-secret").hexdigest()
  cls.server=ThreadingHTTPServer(("127.0.0.1",0),collector.Handler)
  cls.thread=threading.Thread(target=cls.server.serve_forever,daemon=True);cls.thread.start()
  cls.base="http://127.0.0.1:%d"%cls.server.server_address[1]
 @classmethod
 def tearDownClass(cls):
  cls.server.shutdown();cls.server.server_close();cls.tmp.cleanup()
 def request(self,path,method="GET",body=None,token=None):
  data=None if body is None else json.dumps(body).encode()
  headers={}
  if data is not None:headers["Content-Type"]="application/json"
  if token:headers["Authorization"]="Bearer "+token
  req=urllib.request.Request(self.base+path,data=data,headers=headers,method=method)
  with urllib.request.urlopen(req,timeout=3) as r:return r.status,json.loads(r.read() or b"{}")
 def test_gateway_ingest_snapshot_outbox_and_route_receipt(self):
  payload={"gateway":{"gateway_id":"gw-a","label":"Venice relay","transport":"meshtastic","overlay":"wireguard","locality":"Venice","authorized":True,"send_enabled":True},"nodes":[{"node_id":"1234abcd","label":"Node A","send_enabled":True,"receive_enabled":True}],"channels":[{"channel_id":"primary","channel_label":"Primary","preset":"LONG_FAST","send_enabled":True}],"events":[{"event_id":"ev-1","transport":"meshtastic","node_id":"1234abcd","channel_id":"primary","channel_label":"Primary","preset":"LONG_FAST","direction":"rx","observed_at":"2026-12-10T08:00:00Z","payload_bytes":18,"delivery_state":"observed","privacy_class":"private","payload_preview":"must be redacted"}],"observations":[{"transport":"meshtastic","channel_id":"primary","channel_label":"Primary","preset":"LONG_FAST","observed_at":"2026-12-10T08:00:00Z","rssi_dbm":-93,"snr_db":4.5,"airtime_us":32000,"source":"gateway-radio-metrics","confidence_permille":900}]}
  status,out=self.request("/api/v1/gateways/gw-a/events","POST",payload,"gateway-secret");self.assertEqual(status,202);self.assertEqual(out["accepted"],1)
  status,public=self.request("/api/v1/snapshot");self.assertEqual(status,200);self.assertEqual(public["messages_1m"],1);self.assertEqual(public["privacy"],"aggregate-only");self.assertNotIn("nodes",public);self.assertNotIn("recent_events",public)
  with self.assertRaises(urllib.error.HTTPError) as err:self.request("/api/v1/operator/snapshot")
  self.assertEqual(err.exception.code,401)
  status,snap=self.request("/api/v1/operator/snapshot",token="room-secret");self.assertEqual(status,200);self.assertEqual(snap["traffic_1m"]["messages"],1);self.assertIsNone(snap["recent_events"][0]["payload_preview"]);self.assertEqual(snap["spectrum_observations"][0]["rssi_dbm"],-93)
  status,msg=self.request("/api/v1/messages","POST",{"gateway_id":"gw-a","destination_id":"1234abcd","channel_id":"primary","payload":"hello mesh","client_nonce":"nonce-1","expires_at_epoch":time.time()+120},"room-secret")
  self.assertEqual(status,202)
  status,replay=self.request("/api/v1/messages","POST",{"gateway_id":"gw-a","destination_id":"1234abcd","channel_id":"primary","payload":"hello mesh","client_nonce":"nonce-1","expires_at_epoch":time.time()+120},"room-secret")
  self.assertEqual(replay["message_id"],msg["message_id"]);self.assertTrue(replay["idempotent_replay"])
  status,box=self.request("/api/v1/gateways/gw-a/outbox",token="gateway-secret");self.assertEqual(status,200);self.assertEqual(box["messages"][0]["message_id"],msg["message_id"])
  receipt={"message_id":msg["message_id"],"status":"delivered","route_observation":{"destination_id":"1234abcd","next_hop_id":"gw-a","transport":"meshtastic","latency_ms":240,"hops":2,"rssi_dbm":-93,"snr_db":4.5}}
  self.request("/api/v1/gateways/gw-a/receipts","POST",receipt,"gateway-secret")
  status,replay_receipt=self.request("/api/v1/gateways/gw-a/receipts","POST",receipt,"gateway-secret")
  self.assertEqual(status,200);self.assertTrue(replay_receipt["idempotent_replay"])
  _,snap=self.request("/api/v1/operator/snapshot",token="room-secret");self.assertEqual(snap["routes"][0]["successes"],1)
  with self.assertRaises(urllib.error.HTTPError) as err:self.request("/api/v1/gateways")
  self.assertEqual(err.exception.code,401)
 def test_meshcore_allows_channel_datagram_not_per_node_unicast(self):
  payload={"gateway":{"gateway_id":"gw-mc","label":"MeshCore Venice","transport":"meshcore","overlay":"wireguard","locality":"Venice","authorized":True,"send_enabled":True},"nodes":[{"node_id":"peer-1","label":"MeshCore peer","send_enabled":False,"receive_enabled":True}],"channels":[{"channel_id":"meshcore-community","channel_label":"Community","preset":"MESHCORE_CHANNEL","send_enabled":True}],"events":[]}
  self.request("/api/v1/gateways/gw-mc/events","POST",payload,"meshcore-secret")
  status,group=self.request("/api/v1/messages","POST",{"gateway_id":"gw-mc","destination_id":"@channel","channel_id":"meshcore-community","payload":"hello MeshCore","client_nonce":"mc-group"},"room-secret")
  self.assertEqual(status,202)
  with self.assertRaises(urllib.error.HTTPError) as err:self.request("/api/v1/messages","POST",{"gateway_id":"gw-mc","destination_id":"peer-1","channel_id":"meshcore-community","payload":"direct hello","client_nonce":"mc-peer"},"room-secret")
  self.assertEqual(err.exception.code,403)
 def test_gateway_inventory_reconciles_removed_nodes_and_channels(self):
  first={"gateway":{"gateway_id":"gw-a","transport":"meshtastic","authorized":True},"nodes":[{"node_id":"n1"}],"channels":[{"channel_id":"c1"}],"events":[]}
  self.request("/api/v1/gateways/gw-a/events","POST",first,"gateway-secret")
  second={"gateway":{"gateway_id":"gw-a","transport":"meshtastic","authorized":True},"nodes":[],"channels":[],"events":[]}
  self.request("/api/v1/gateways/gw-a/events","POST",second,"gateway-secret")
  _,snap=self.request("/api/v1/operator/snapshot",token="room-secret")
  self.assertEqual(snap["nodes"],[])
  self.assertFalse(any(x["channel_id"]=="c1" for x in snap["channels"]))

 def test_channel_join_requires_auth_and_returns_subscription(self):
  payload={"gateway":{"gateway_id":"gw-a","transport":"meshtastic"},"nodes":[],"channels":[{"channel_id":"c1"}],"events":[]}
  self.request("/api/v1/gateways/gw-a/events","POST",payload,"gateway-secret")
  with self.assertRaises(urllib.error.HTTPError) as err:self.request("/api/v1/channels/c1/join","POST",{"client_id":"test"})
  self.assertEqual(err.exception.code,401)
  status,joined=self.request("/api/v1/channels/c1/join","POST",{"client_id":"test"},"room-secret")
  self.assertEqual(status,202);self.assertTrue(joined["subscription"])

 def test_event_schema_rejects_invalid_measurement_types(self):
  with self.assertRaises(ValueError):
   collector.clean_event({"event_id":"bad","transport":"meshtastic","node_id":"n","channel_id":"c","direction":"rx","observed_at":"2026-12-10T08:00:00Z","payload_bytes":3,"delivery_state":"observed","rssi_dbm":"-90"},"gw")
  with self.assertRaises(ValueError):
   collector.clean_observation({"transport":"meshtastic","channel_id":"c","source":"radio","observed_at":"2026-12-10T08:00:00Z","confidence_permille":2000,"airtime_us":10},"gw")

 def test_gateway_authentication_is_required(self):
  with self.assertRaises(urllib.error.HTTPError) as err:self.request("/api/v1/gateways/gw-a/events","POST",{"events": []})
  self.assertEqual(err.exception.code,401)
 def test_event_redaction_and_validation(self):
  e=collector.clean_event({"event_id":"x","transport":"meshcore","node_id":"n","channel_id":"c","preset":"p","direction":"rx","observed_at":"2026-12-10T08:00:00Z","payload_bytes":3,"delivery_state":"observed","privacy_class":"private","payload_preview":"secret"},"gw")
  self.assertIsNone(e["payload_preview"])
  with self.assertRaises(ValueError):collector.clean_event({"event_id":"bad"},"gw")
if __name__=="__main__":unittest.main()
