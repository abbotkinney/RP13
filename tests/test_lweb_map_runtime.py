import unittest
import rp13_codec as codec
from rp13_engine import UnifiedRP13Engine
from lweb_resource_engine import LWebResourceEngine, ResolvePolicy, ResolveStatus
from lweb_map_runtime import LWebMapRuntime

class LWebMapRuntimeTests(unittest.TestCase):
    def setUp(self):
        self.engine=UnifiedRP13Engine(codec.pack_anchor(339872400,-1184491600))
        self.engine.register_template(1,slots={1,2},actions={1})
        self.resources=LWebResourceEngine(); self.resources.register_namespace("venice",allow_unsigned=True)
        self.body=b"real local resource object"
        self.resources.publish_local(name="lweb://venice/home",body=self.body,revision=1,issued_at=1,publisher="test-publisher")
        self.resources.bind_rp13_slot(7,1,2,"lweb://venice/home")
        self.runtime=LWebMapRuntime(self.engine,self.resources)

    def test_only_admitted_engine_state_becomes_map_observation(self):
        rejected=self.runtime.process_frame(bytes(12),now_ms=1000)
        self.assertFalse(rejected.engine_result.accepted)
        self.assertEqual(self.runtime.snapshot()["observations"],[])
        self.runtime.process_frame(codec.pack_hello(7,0,self.engine.anchor_hash,1),now_ms=1010,peer_context=7)
        result=self.runtime.process_frame(codec.pack_keyframe(7,339872400,-1184491600,1),now_ms=1020,peer_context=7)
        self.assertTrue(result.engine_result.accepted)
        snap=self.runtime.snapshot(); node=next(n for n in snap["nodes"] if n["id"]=="rp13:7")
        self.assertAlmostEqual(node["lat"],33.98724)
        self.assertEqual(node["authorization"],"not-authorized")
        self.assertTrue(snap["observations"])

    def test_fax_capability_and_framebuffer_are_projected_to_topology(self):
        hello = codec.pack_hello(7, codec.CAP_TABLE | codec.CAP_FAX,
                                 self.engine.anchor_hash, 1)
        result = self.runtime.process_frame(hello, now_ms=1000, peer_context=7)
        self.assertTrue(result.engine_result.accepted)
        node = next(n for n in self.runtime.snapshot()["nodes"] if n["id"] == "rp13:7")
        self.assertEqual(node["capabilities_mask"], codec.CAP_TABLE | codec.CAP_FAX)
        self.assertEqual(node["framebuffer"]["width"], 80)
        self.assertEqual(node["framebuffer"]["height"], 60)
        self.assertEqual(len(node["framebuffer"]["hex"]), 1200)

    def test_resource_engine_resolves_only_accepted_applied_patch(self):
        self.runtime.process_frame(codec.pack_hello(7,0,self.engine.anchor_hash,1),now_ms=1000,peer_context=7)
        self.runtime.process_frame(codec.pack_web_open(1,1,7,0,0,"home"),now_ms=1010,peer_context=7)
        patch=codec.pack_web_patch_ex(7,1,2,"VENICE")
        result=self.runtime.process_frame(patch,now_ms=1020,peer_context=7)
        resolved=self.runtime.resolve_resource(result.engine_result,now_s=2,policy=ResolvePolicy(allow_unverified=True))
        self.assertEqual(resolved.status,ResolveStatus.FOUND_LOCAL_CURRENT)
        self.assertEqual(resolved.body,self.body)
        snap=self.runtime.snapshot();resource=next(n for n in snap["nodes"] if n["kind"]=="lweb-resource")
        self.assertEqual(resource["metadata"]["rid"],resolved.rid)
        binding=next(l for l in snap["links"] if l["kind"]=="rp13-resource-binding")
        self.assertEqual(binding["from"],"rp13:7");self.assertEqual(binding["to"],resource["id"])
        self.assertTrue(any(o["kind"]=="resource-resolution" for o in snap["observations"]))

    def test_rejected_resource_event_does_not_enter_map(self):
        rejected=self.runtime.process_frame(bytes(12),now_ms=1000)
        before=self.runtime.snapshot()
        result=self.runtime.resolve_resource(rejected.engine_result,now_s=1)
        self.assertEqual(result.status,ResolveStatus.RP13_EVENT_REJECTED)
        self.assertEqual(self.runtime.snapshot(),before)

    def test_cmom_and_rlink_records_remain_non_authoritative(self):
        self.runtime.import_cmom({"nodes":[{"id":"asset-1"},{"id":"asset-2"}],"links":[{"id":"rel-1","from":"asset-1","to":"asset-2"}]})
        self.runtime.import_rlink({"nodes":[{"id":"edge-a","lweb_membership":"member","delivery_mode":"store-forward","transports":["rf"],"last_round_trip_ms":9000,"round_trip_ms":1250,"reliability":0.97},{"id":"edge-b"}],"links":[{"id":"path-1","from":"edge-a","to":"edge-b","state":"verified","transport":"rf","last_round_trip_ms":9000,"round_trip_ms":1250}]})
        snap=self.runtime.snapshot()
        self.assertTrue(all(n["authorization"]=="not-authorized" for n in snap["nodes"]))
        self.assertEqual(len(snap["links"]),2)
        edge=next(l for l in snap["links"] if l["id"]=="rlink-link:path-1")
        endpoint=next(n for n in snap["nodes"] if n["id"]=="rlink:edge-a")
        self.assertEqual(edge["transport"],"rf");self.assertEqual(edge["state"],"verified")
        self.assertEqual(endpoint["membership"],"member");self.assertEqual(endpoint["delivery_mode"],"store-forward")
        self.assertEqual(endpoint["transports"],["rf"]);self.assertEqual(endpoint["round_trip_ms"],1250)
        self.assertFalse(snap["mnp"]["enabled"])

if __name__=="__main__":unittest.main()
