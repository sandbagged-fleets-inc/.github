import json
import unittest
from datetime import datetime, timezone
from collector import collect_once, LOGINS, ORG, KEY

class Source:
    ORG = ORG
    calls = 0
    def all_org_repos(self):
        self.calls += 1
        return [{"id":17,"name":"private-secret","private":True,"owner":{"login":ORG}}]
    def contributions(self, repos, *, private, allowed):
        self.calls += 1
        assert private is True and allowed == LOGINS
        return {"kyroxova":{"commits":4,"opened":2,"reviewed":7,"repos":{"private-secret"}}}

class TestCollector(unittest.TestCase):
    clock = staticmethod(lambda: datetime(2026,1,1,2,3,4,tzinfo=timezone.utc))
    def run_collect(self, source, **kwargs):
        return collect_once(source, clock=self.clock, expected_repo_ids=[17], **kwargs)
    def test_explicit_scope_and_dry_run(self):
        src = Source()
        self.assertEqual(self.run_collect(src)["status"], "authorization_required")
        self.assertEqual(src.calls,0)
        r = self.run_collect(src,owner_authorized=True)
        self.assertEqual(r["status"],"collected_dry_run")
        self.assertEqual(r["snapshot"]["observed_at"],"2026-01-01T02:03:04Z")
        self.assertEqual(set(r["snapshot"]["crew"]),LOGINS)
        self.assertNotIn("private-secret",json.dumps(r))
        self.assertEqual(r["snapshot"]["crew"]["kyroxova"]["reviewed"],7)
    def test_exact_inventory_required(self):
        src = Source()
        r = collect_once(src, owner_authorized=True, expected_repo_ids=[17,18])
        self.assertEqual(r["status"],"inventory_unverified")
        self.assertEqual(src.calls,1)
    def test_rate_error_preserves_last_known_good(self):
        src = Source()
        def fail(*args,**kwargs):
            raise RuntimeError("429 private-secret token")
        src.contributions = fail
        calls = []
        r=self.run_collect(src,owner_authorized=True,publisher=lambda *args:calls.append(args),publish_authorized=True)
        self.assertEqual(r,{"status":"collection_failed","retry_after_seconds":3600,"failure_stage":"contributions","failure_kind":"unknown"})
        self.assertNotIn("private-secret", json.dumps(r))
        self.assertEqual(calls,[])
    def test_separate_publish_authorization_and_ack(self):
        src=Source()
        calls=[]
        def publish(key,value):
            calls.append((key,value))
            return True
        self.assertEqual(self.run_collect(src,owner_authorized=True,publisher=publish)["status"],"authorization_required")
        self.assertEqual(calls,[])
        r=self.run_collect(src,owner_authorized=True,publisher=publish,publish_authorized=True)
        self.assertEqual(r["status"],"published")
        self.assertEqual(calls[0][0],KEY)
        self.assertEqual(json.loads(calls[0][1]),r["snapshot"])
        self.assertNotIn("private-secret",calls[0][1])
        self.assertEqual(self.run_collect(src,owner_authorized=True,publisher=lambda *a:False,publish_authorized=True)["status"],"publication_unconfirmed")
    def test_invalid_counts(self):
        src=Source()
        src.contributions=lambda *a,**k:{"kyroxova":{"commits":True}}
        self.assertEqual(self.run_collect(src,owner_authorized=True)["status"],"aggregate_unverified")

if __name__ == "__main__":
    unittest.main()
