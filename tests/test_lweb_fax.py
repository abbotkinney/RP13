import hashlib,os,tempfile,unittest
import rp13_codec as codec
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from lweb_fax import DurableFaxCustodyStore,FaxBundle,FaxError,LWebFaxService,sign_reconstruction_receipt,verify_reconstruction_receipt
from digital_fax import render_fax_tiff,inspect_fax_tiff
from rp13_engine import UnifiedRP13Engine
from lweb_resource_engine import LWebResourceEngine,ResolvePolicy,ResolveStatus
from lweb_map_runtime import LWebMapRuntime

def frames():
    return tuple(codec.pack_fax_delta(y,bytes((y*17+x*13)&255 for x in range(10))) for y in range(60))
def public_bytes(key):
    return key.public_key().public_bytes(serialization.Encoding.Raw,serialization.PublicFormat.Raw)

class LWebFaxTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.db=os.path.join(self.tmp.name,"custody.sqlite3")
        self.engine=UnifiedRP13Engine(codec.pack_anchor(339872400,-1184491600))
        self.resources=LWebResourceEngine(max_resource_bytes=65536);self.resources.register_namespace("venice",allow_unsigned=True)
        self.runtime=LWebMapRuntime(self.engine,self.resources);self.store=DurableFaxCustodyStore(self.db)
        self.key=Ed25519PrivateKey.generate();self.baseline=bytes(600);self.expected=bytearray(self.baseline)
        for frame in frames():
            d=codec.decode(frame);start=d["row_y"]*10
            for i,value in enumerate(d["xor_mask"]):self.expected[start+i]^=value
        self.bundle=FaxBundle(bytes.fromhex("00112233445566778899aabbccddeeff"),42,7,
            hashlib.sha256(self.baseline).hexdigest(),frames(),1700000000,(42,9),
            hashlib.sha256(self.expected).hexdigest())
    def tearDown(self):self.store.close();self.tmp.cleanup()

    def test_binary_bundle_codec_and_exact_length(self):
        raw=self.bundle.encode()
        self.assertEqual(raw[:4],b"LWFB");self.assertEqual(len(raw),109+4+60*13)
        self.assertEqual(FaxBundle.decode(raw),self.bundle)
        with self.assertRaises(FaxError):FaxBundle.decode(raw[:-1])
        with self.assertRaises(FaxError):FaxBundle.decode(raw+b"\0")

    def test_rp13_frames_are_exactly_13_bytes_and_framebuffer_is_600(self):
        self.assertEqual(len(frames()),60);self.assertEqual(len(self.expected),600)
        self.assertTrue(all(len(f)==13 and f[0]==codec.OP_FAX_DELTA for f in frames()))
        self.assertEqual([codec.decode(f)["row_y"] for f in frames()],list(range(60)))

    def test_sqlite_custody_survives_restart_and_hash_chains_events(self):
        name="lweb://venice/fax/transfers/"+self.bundle.transfer_id.hex()
        self.store.enqueue(self.bundle,name,custody_node=9,now_s=100)
        self.store.append_custody_hop(self.bundle.transfer_id,9,now_s=101,detail=b"relay accepted")
        before=self.store.get(self.bundle.transfer_id);self.store.close();self.store=DurableFaxCustodyStore(self.db)
        after=self.store.get(self.bundle.transfer_id)
        self.assertEqual(after["bundle"],self.bundle.encode());self.assertEqual(after["state"],"QUEUED")
        self.assertEqual(after["custody_chain_hash"],before["custody_chain_hash"])
        self.assertEqual([e["action"] for e in self.store.events(self.bundle.transfer_id)],["QUEUED","CUSTODY_HOP"])

    def test_ed25519_receipt_verification_and_tamper_detection(self):
        raw=sign_reconstruction_receipt(self.bundle,bytes(self.expected),7,200,self.key);pub=public_bytes(self.key)
        self.assertEqual(verify_reconstruction_receipt(raw,pub).result_cid,hashlib.sha256(self.expected).hexdigest())
        with self.assertRaises(FaxError):verify_reconstruction_receipt(raw[:-1]+bytes([raw[-1]^1]),pub)

    def test_partial_and_duplicate_rows_cannot_claim_complete_reconstruction(self):
        partial=FaxBundle(self.bundle.transfer_id,42,7,self.bundle.baseline_cid,self.bundle.frames[:2],100,(42,))
        with self.assertRaises(FaxError):sign_reconstruction_receipt(partial,bytes(self.expected),7,200,self.key)
        with self.assertRaises(FaxError):FaxBundle(self.bundle.transfer_id,42,7,self.bundle.baseline_cid,(frames()[0],frames()[0]),100,(42,))

    def test_authenticated_receive_integrates_unified_engine_resource_and_map(self):
        service=LWebFaxService(self.runtime,self.resources,self.store,local_node_id=7,
            session_verifier=lambda context,node:context=="rfc0014-authenticated" and node==42,receipt_private_key=self.key)
        receipt=service.receive_bundle(self.bundle.encode(),hello_frame=codec.pack_hello(42,4,self.engine.anchor_hash,10),
            baseline=self.baseline,session_context="rfc0014-authenticated",now_ms=1000,now_s=200,
            framebuffer_resource_name="lweb://venice/fax/frames/"+self.bundle.transfer_id.hex(),publisher="node-7")
        self.assertEqual(verify_reconstruction_receipt(receipt,public_bytes(self.key)).result_cid,hashlib.sha256(self.expected).hexdigest())
        self.assertEqual(bytes(self.engine.state.fax[42]),bytes(self.expected))
        self.assertEqual(self.store.get(self.bundle.transfer_id)["state"],"RECONSTRUCTED")
        snap=self.runtime.snapshot()
        self.assertTrue(any(n["kind"]=="lweb-fax-transfer" for n in snap["nodes"]))
        self.assertTrue(any(l["kind"]=="fax-resource-transfer" for l in snap["links"]))

    def test_session_or_baseline_failure_precedes_fax_mutation(self):
        service=LWebFaxService(self.runtime,self.resources,self.store,local_node_id=7,
            session_verifier=lambda context,node:False,receipt_private_key=self.key)
        args=dict(hello_frame=codec.pack_hello(42,4,self.engine.anchor_hash,10),baseline=self.baseline,
            session_context=None,now_ms=1000,now_s=200,framebuffer_resource_name="lweb://venice/fax/frames/x",publisher="node-7")
        with self.assertRaises(PermissionError):service.receive_bundle(self.bundle.encode(),**args)
        service.session_verifier=lambda context,node:True
        with self.assertRaises(FaxError):service.receive_bundle(self.bundle.encode(),**{**args,"baseline":bytes([1])+bytes(599)})
        self.assertNotIn(42,self.engine.state.fax)

    def test_custody_release_requires_valid_receiver_receipt(self):
        name="lweb://venice/fax/transfers/"+self.bundle.transfer_id.hex()
        self.store.enqueue(self.bundle,name,custody_node=9,now_s=100)
        self.store.transition(self.bundle.transfer_id,"TRANSMITTED",node=9,now_s=110)
        receipt=sign_reconstruction_receipt(self.bundle,bytes(self.expected),7,120,self.key)
        self.store.transition(self.bundle.transfer_id,"RECONSTRUCTED",node=7,now_s=120,receipt=receipt)
        self.assertFalse(self.store.get(self.bundle.transfer_id)["released"])
        self.store.verify_and_release(self.bundle.transfer_id,receipt,public_bytes(self.key),relay=9,now_s=130)
        self.assertTrue(self.store.get(self.bundle.transfer_id)["released"])
        self.assertEqual(self.store.get(self.bundle.transfer_id)["state"],"VERIFIED")
        with self.assertRaises(FaxError):self.store.transition(self.bundle.transfer_id,"TRANSMITTED",node=9,now_s=131)

    def test_bundle_is_resolvable_from_canonical_resource_manager(self):
        service=LWebFaxService(self.runtime,self.resources,self.store,local_node_id=9,
            session_verifier=lambda context,node:True,receipt_private_key=self.key)
        name="lweb://venice/fax/transfers/"+self.bundle.transfer_id.hex()
        rid=service.queue_for_delivery(self.bundle,name,publisher="node-9",now_s=100)
        result=self.resources.resolve(name,now_s=101,policy=ResolvePolicy(allow_unverified=True))
        self.assertEqual(result.status,ResolveStatus.FOUND_LOCAL_CURRENT);self.assertEqual(result.rid,rid)
        self.assertEqual(result.body,self.bundle.encode())

    def test_group4_tiff_contains_digital_fax_page(self):
        raw=render_fax_tiff(self.bundle.encode(),bytes(self.expected),transfer_id=self.bundle.transfer_id.hex(),
            baseline_cid=self.bundle.baseline_cid,result_cid=self.bundle.result_cid)
        info=inspect_fax_tiff(raw)
        self.assertEqual(info["width"],1728);self.assertEqual(info["compression"],4);self.assertGreater(info["height"],1600)

if __name__=="__main__":unittest.main()
