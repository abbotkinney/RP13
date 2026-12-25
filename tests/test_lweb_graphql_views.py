import json
import threading
import unittest
from http.server import HTTPServer
from types import SimpleNamespace
from urllib.request import urlopen
from urllib.error import HTTPError

from rp13_rpj_server import Gateway, make_handler


class _Nozzle:
    def admit_egress(self, identity=None, **kwargs):
        return SimpleNamespace(allowed=True)


class LWebGraphQLReadViewsTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        gateway = SimpleNamespace(
            allowed_origins=frozenset(),
            session_issuer=None,
            nozzle=_Nozzle(),
            topology_snapshot=lambda **kwargs: {
                "schema_version": 1, "revision": 7,
                "nodes": [{"id": "mnp:n1", "authorization": "not-authorized"}],
                "nodes_total": 1, "links": [], "links_total": 0,
                "observations": [], "observations_total": 0,
                "mnp": {"version": "lweb.mnp/1", "accepted": True},
                "offset": kwargs.get("offset", 0), "limit": kwargs.get("limit", 100),
                "next_offset": None,
            },
            resource_catalog=lambda **kwargs: {
                "resources": [{
                    "canonical_name": "lweb://demo/hello.json",
                    "rid": "a" * 64, "cid": "b" * 64, "revision": 2,
                    "size": 2, "media_type": "application/json", "schema_id": None,
                    "schema_version": None, "issued_at": 100, "expires_at": None,
                    "expired": False, "publisher": "test-publisher",
                    "dependencies": [], "signature_present": False,
                }],
                "total": 1, "offset": kwargs.get("offset", 0),
                "limit": kwargs.get("limit", 100), "next_offset": None,
            },
            page_params=Gateway.page_params,
        )
        cls.server = HTTPServer(("127.0.0.1", 0), make_handler(gateway))
        cls.server.gateway = gateway
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()
        cls.base = f"http://127.0.0.1:{cls.server.server_port}"

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()
        cls.thread.join(timeout=2)

    def get_json(self, path):
        with urlopen(self.base + path, timeout=2) as response:
            return json.loads(response.read())

    def test_topology_endpoint_is_read_only_snapshot(self):
        data = self.get_json("/v1/topology")
        self.assertEqual(data["revision"], 7)
        self.assertEqual(data["nodes"][0]["id"], "mnp:n1")
        self.assertEqual(data["nodes"][0]["authorization"], "not-authorized")

    def test_resource_endpoint_returns_metadata_only(self):
        data = self.get_json("/v1/resources")
        self.assertEqual(data["resources"][0]["canonical_name"], "lweb://demo/hello.json")
        self.assertNotIn("body", data["resources"][0])
        self.assertNotIn("signature", data["resources"][0])

    def test_invalid_pagination_is_rejected(self):
        with self.assertRaises(HTTPError) as error:
            urlopen(self.base + "/v1/resources?limit=9999", timeout=2)
        self.assertEqual(error.exception.code, 400)

    def test_resource_catalog_uses_latest_manifest_metadata(self):
        manifest = SimpleNamespace(
            canonical_name="lweb://demo/item.json", rid="a" * 64, cid="b" * 64,
            revision=3, size=12, media_type="application/json", schema_id=None,
            schema_version=None, issued_at=100, expires_at=None, publisher="publisher",
            dependencies=(), signature=b"signature-bytes",
        )
        fake = SimpleNamespace(resource_engine=SimpleNamespace(manifests={manifest.rid: [manifest]}))
        result = Gateway.resource_catalog(fake)
        self.assertEqual(result["total"], 1)
        self.assertTrue(result["resources"][0]["signature_present"])
        self.assertNotIn("signature", result["resources"][0])
        self.assertNotIn("body", result["resources"][0])

    def test_topology_snapshot_reads_existing_map_runtime(self):
        snapshot = {
            "schema_version": 1, "revision": 9, "nodes": [{"id": "rp13:1"}],
            "links": [], "observations": [], "mnp": {"accepted": True},
        }
        fake = SimpleNamespace(map_runtime=SimpleNamespace(snapshot=lambda: snapshot))
        result = Gateway.topology_snapshot(fake, offset=0, limit=10)
        self.assertEqual(result["revision"], 9)
        self.assertEqual(result["nodes"][0]["id"], "rp13:1")

    def test_page_limits_are_bounded(self):
        self.assertEqual(Gateway.page_params({"offset": ["12"], "limit": ["25"]}), (12, 25))
        with self.assertRaises(ValueError):
            Gateway.page_params({"limit": ["501"]})


if __name__ == "__main__":
    unittest.main()
