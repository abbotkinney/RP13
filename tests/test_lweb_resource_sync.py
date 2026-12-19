import unittest
from lweb_resource_engine import LWebResourceEngine
from lweb_resource_sync import CacheState, InventoryError, LWebResourceSync, build_inventory, compare_inventories, plan_fetch_candidates


class LWebResourceSyncTests(unittest.TestCase):
    def setUp(self):
        self.engine = LWebResourceEngine()
        self.engine.register_namespace("venice", allow_unsigned=True)
        self.name = "lweb://venice/status/board"

    def publish(self, revision, body):
        return self.engine.publish_local(name=self.name, body=body, revision=revision,
            media_type="text/plain", issued_at=revision, publisher="node-a")

    def test_matching_history(self):
        self.publish(1, b"A")
        inventory = build_inventory(self.engine)
        self.assertEqual(compare_inventories(inventory, inventory)[0].state, CacheState.MATCHED)

    def test_longer_peer_history_is_candidate_not_automatic_update(self):
        first = self.publish(1, b"A")
        local = build_inventory(self.engine)
        remote = {"schema":"lweb.resource.inventory/1","version":1,"resources":[{
            "rid":first.rid,"versions":[
                {"revision":1,"cid":first.cid,"size":1,"canonical_name":self.name,"publisher":"node-a","issued_at":1,"expires_at":None,"schema_id":None,"schema_version":None},
                {"revision":2,"cid":"b"*64,"size":1,"canonical_name":self.name,"publisher":"node-a"}]}]}
        diff = compare_inventories(local, remote)
        self.assertEqual(diff[0].state, CacheState.UPDATE_CANDIDATE)
        plan = plan_fetch_candidates(diff)[0]
        self.assertEqual(plan["expected_revision"], 2)
        self.assertTrue(plan["requires_manifest_verification"])

    def test_older_peer_history_is_not_a_downgrade(self):
        first = self.publish(1, b"A")
        self.publish(2, b"B")
        local = build_inventory(self.engine)
        remote = {"schema":"lweb.resource.inventory/1","version":1,"resources":[{
            "rid":first.rid,"versions":[{"revision":1,"cid":first.cid,"size":1,
                "canonical_name":self.name,"publisher":"node-a","issued_at":1,"expires_at":None,"schema_id":None,"schema_version":None}]}]}
        self.assertEqual(compare_inventories(local, remote)[0].state, CacheState.REMOTE_STALE)

    def test_extra_old_peer_history_does_not_create_false_update(self):
        current = self.publish(2, b"B")
        local = build_inventory(self.engine)
        remote = {"schema":"lweb.resource.inventory/1","version":1,"resources":[{
            "rid":current.rid,"versions":[
                {"revision":1,"cid":"a"*64,"size":1,"canonical_name":self.name,"publisher":"node-a"},
                {"revision":2,"cid":current.cid,"size":1,"canonical_name":self.name,"publisher":"node-a","issued_at":2,"expires_at":None,"schema_id":None,"schema_version":None}
            ]}]}
        self.assertEqual(compare_inventories(local, remote)[0].state, CacheState.MATCHED)

    def test_same_revision_different_content_is_conflict(self):
        first = self.publish(1, b"A")
        remote = {"schema":"lweb.resource.inventory/1","version":1,"resources":[{
            "rid":first.rid,"versions":[{"revision":1,"cid":"c"*64,"size":1,
                "canonical_name":self.name,"publisher":"node-a"}]}]}
        self.assertEqual(compare_inventories(build_inventory(self.engine), remote)[0].state, CacheState.CONFLICT)

    def test_divergent_older_revision_is_conflict_even_when_latest_matches(self):
        self.publish(1, b"A")
        current = self.publish(2, b"B")
        local = build_inventory(self.engine)
        remote = {"schema":"lweb.resource.inventory/1","version":1,"resources":[{
            "rid":current.rid,"versions":[
                {"revision":1,"cid":"d"*64,"size":1,"canonical_name":self.name,"publisher":"node-a","issued_at":1,"expires_at":None,"schema_id":None,"schema_version":None},
                {"revision":2,"cid":current.cid,"size":1,"canonical_name":self.name,"publisher":"node-a","issued_at":2,"expires_at":None,"schema_id":None,"schema_version":None}
            ]}]}
        self.assertEqual(compare_inventories(local, remote)[0].state, CacheState.CONFLICT)

    def test_missing_local_resource_becomes_fetch_candidate(self):
        first = self.publish(1, b"A")
        remote = build_inventory(self.engine)
        empty = {"schema":"lweb.resource.inventory/1","version":1,"resources":[]}
        diff = compare_inventories(empty, remote)[0]
        self.assertEqual(diff.state, CacheState.MISSING_LOCAL)
        self.assertEqual(plan_fetch_candidates([diff])[0]["expected_cid"], first.cid)

    def test_invalid_inventory_and_budget_are_rejected(self):
        with self.assertRaises(InventoryError):
            compare_inventories({}, {})
        with self.assertRaises(InventoryError):
            plan_fetch_candidates([], max_bytes=-1)

    def test_facade_uses_existing_resource_cache(self):
        self.publish(1, b"A")
        self.assertEqual(LWebResourceSync(self.engine, node_id="phone").inventory()["node_id"], "phone")


if __name__ == "__main__":
    unittest.main()
