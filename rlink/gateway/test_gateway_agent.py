import unittest
from gateway_agent import GatewayAgent

class FakeAgent(GatewayAgent):
 def __init__(self,responses):
  super().__init__("http://collector","gw","gw-token","http://native","native-token")
  self.responses=list(responses);self.calls=[]
 def request_json(self,url,method="GET",body=None,token=None):
  self.calls.append((url,method,body,token));return self.responses.pop(0)

class GatewayAgentTests(unittest.TestCase):
 def test_outbox_command_uses_native_stack_and_reports_custody(self):
  message={"message_id":"m-1","destination_id":"@channel","channel_id":"community","payload":"hello","expires_at":9999999999}
  a=FakeAgent([{"messages":[message]},{"status":"custody"},{"state":"custody"}])
  self.assertEqual(a.poll_once(),[("m-1","custody")])
  self.assertTrue(a.calls[1][0].endswith("/api/v1/send"))
  self.assertEqual(a.calls[1][2]["idempotency_key"],"m-1")
  self.assertEqual(a.calls[2][2]["status"],"custody")
 def test_unknown_native_result_is_retried_not_reported_delivered(self):
  message={"message_id":"m-2","destination_id":"n","channel_id":"c","payload":"hello","expires_at":9999999999}
  a=FakeAgent([{"messages":[message]},{"status":"accepted"}])
  self.assertEqual(a.poll_once(),[("m-2","retry")])
  self.assertEqual(len(a.calls),2)
if __name__=="__main__":unittest.main()
