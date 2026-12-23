import os, sys, tempfile, unittest
from unittest.mock import patch
from reticulum_native_adapter import ReticulumAdapter

class FakeReceipt:
    SENT=0
    DELIVERED=1
    FAILED=2
    CULLED=3
    def __init__(self): self.status=self.DELIVERED
    def set_delivery_callback(self,cb): self.delivery=cb
    def set_timeout_callback(self,cb): self.timeout=cb
    def set_timeout(self,t):
        self.timeout_s=t
        if self.status==self.SENT:self.timeout(self)
    def get_status(self): return self.status
    def get_rtt(self): return 0.25
class FakeLink:
    def __init__(self,destination,established_callback=None,closed_callback=None):
        self.destination=destination
        if established_callback: established_callback(self)
    def set_packet_callback(self,cb): self.packet_callback=cb
class FakePacket:
    ENCRYPTED_MDU=383
    next_status=FakeReceipt.DELIVERED
    last_receipt=None
    def __init__(self,destination,payload): self.destination=destination;self.payload=payload
    def send(self):
        receipt=FakeReceipt()
        receipt.status=self.next_status
        type(self).last_receipt=receipt
        return receipt
class FakeDestination:
    OUT=1
    SINGLE=2
    def __init__(self,*args): self.args=args
class FakeIdentity:
    @staticmethod
    def recall(raw): return object()
class FakeRNS:
    Identity=FakeIdentity
    Destination=FakeDestination
    Link=FakeLink
    Packet=FakePacket
    class PacketReceipt:
        SENT=0
        DELIVERED=1
        FAILED=2
        CULLED=3
    class Transport:
        @staticmethod
        def has_path(raw): return True
        @staticmethod
        def request_path(raw): return True
    @staticmethod
    def Reticulum(**kwargs): return object()

class ReticulumAdapterTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        os.environ["RLINK_RETICULUM_STATE_DB"]=os.path.join(self.tmp.name,"native-sends.sqlite3")
    def tearDown(self):
        self.tmp.cleanup()
    def test_allowlisted_destination_sends_through_shared_instance_link(self):
        with patch.dict(sys.modules,{"RNS":FakeRNS}):
            a=ReticulumAdapter(allowlist=["0123456789abcdef0123456789abcdef"])
            result=a.send("0123456789abcdef0123456789abcdef",b"hello","send-hello")
            self.assertEqual(result["status"],"delivered")
            self.assertEqual(result["route_observation"]["transport"],"reticulum-rnode")
    def test_unlisted_destination_is_rejected_before_path_lookup(self):
        with patch.dict(sys.modules,{"RNS":FakeRNS}):
            a=ReticulumAdapter(allowlist=["0123456789abcdef0123456789abcdef"])
            with self.assertRaises(PermissionError): a.send("ffffffffffffffffffffffffffffffff",b"hello","send-unlisted")
    def test_custody_is_followed_by_final_delivery_receipt(self):
        with patch.dict(sys.modules,{"RNS":FakeRNS}):
            FakePacket.next_status=FakeReceipt.SENT
            a=ReticulumAdapter(allowlist=["0123456789abcdef0123456789abcdef"],receipt_timeout=0.01)
            result=a.send("0123456789abcdef0123456789abcdef",b"hello","message-1")
            self.assertEqual(result["status"],"custody")
            duplicate=a.send("0123456789abcdef0123456789abcdef",b"hello","message-1")
            self.assertEqual(duplicate["status"],"custody")
            first_receipt=FakePacket.last_receipt
            self.assertIs(FakePacket.last_receipt,first_receipt)
            FakePacket.last_receipt.status=FakeReceipt.DELIVERED
            final=a.completed_delivery_receipts()
            self.assertEqual(final[0]["status"],"delivered")
            self.assertEqual(final[0]["route_observation"]["latency_ms"],250)
            a.ack_delivery_receipt("message-1")
            self.assertEqual(a.completed_delivery_receipts(),[])
            restarted=ReticulumAdapter(allowlist=["0123456789abcdef0123456789abcdef"])
            replay=restarted.send("0123456789abcdef0123456789abcdef",b"hello","message-1")
            self.assertEqual(replay["status"],"delivered")
            self.assertTrue(replay.get("idempotent_replay",False) is False)
            self.assertIs(FakePacket.last_receipt,first_receipt)
            FakePacket.next_status=FakeReceipt.DELIVERED
    def test_payload_is_bounded_to_reticulum_encrypted_mdu(self):
        with patch.dict(sys.modules,{"RNS":FakeRNS}):
            a=ReticulumAdapter(allowlist=["0123456789abcdef0123456789abcdef"])
            with self.assertRaises(ValueError): a.send("0123456789abcdef0123456789abcdef",b"x"*384,"send-too-large")
if __name__=="__main__": unittest.main()
