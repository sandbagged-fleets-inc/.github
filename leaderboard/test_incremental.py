import tempfile, unittest, json, copy, os
from pathlib import Path
from incremental import Incremental,FULL_INTERVAL,FULL_RETRY,write_private
from collector import collect_once
def sh(n):return f"{n:040x}"
def u(login):return {"type":"User","login":login}
def c(n,login="avery-stone"):return {"sha":sh(n),"author":u(login)}
def p(number,state="open",head=3,updated="2026-01-01"):
    return {"number":number,"state":state,"updated_at":updated,"head":{"sha":sh(head)},"base":{"sha":sh(2)},"user":u("avery-stone")}
class Fake:
    ORG="sandbagged-fleets-inc";DEMO_REPOS=set()
    def __init__(self):
        self.repos=[{"id":1,"owner":{"login":self.ORG},"private":True,"name":"private"}]
        self.history=[c(2),c(1,"kyroxova")];self.prs=[p(1)]
        self.prcommits=[c(3),c(2)];self.reviews=[{"state":"APPROVED","submitted_at":"yes","user":u("adrian-linden")}]*2
        self.calls=[];self.compare=None;self.broken=False
    def all_org_repos(self):return copy.deepcopy(self.repos)
    def repo_api(self,repo):return "/repos/x"
    def get(self,route,private=False):
        self.calls.append(route)
        if "/compare/" in route:return copy.deepcopy(self.compare)
        if route.endswith("per_page=1"):return copy.deepcopy(self.history[:1])
        raise AssertionError(route)
    def pages(self,route,private=False):
        self.calls.append(route)
        if "/commits?sha=" in route:return copy.deepcopy(self.history)
        if route.endswith("state=all"):return copy.deepcopy(self.prs)
        if route.endswith("/reviews"):
            if self.broken:raise RuntimeError("Private organization API request failed; snapshot not updated")
            return copy.deepcopy(self.reviews)
        if route.endswith("/commits"):return copy.deepcopy(self.prcommits)
        raise AssertionError(route)
class Tests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.path=Path(self.tmp.name)/"cache";self.t=100
        self.source=Fake()
    def tearDown(self):self.tmp.cleanup()
    def run_once(self,advance=120):
        self.t+=advance;adapter=Incremental(self.source,self.path,lambda:self.t)
        return collect_once(adapter,owner_authorized=True,expected_repo_ids=[1])
    def test_first_and_steady_state(self):
        r=self.run_once();self.assertEqual(r["status"],"collected_dry_run")
        self.assertEqual(r["snapshot"]["crew"]["avery-stone"],{"commits":2,"opened":1,"reviewed":0})
        self.assertEqual(r["snapshot"]["crew"]["adrian-linden"]["reviewed"],1)
        self.source.calls=[];self.run_once()
        self.assertFalse(any("/commits?sha=" in x or "/pulls/1/commits" in x for x in self.source.calls))
        self.assertIn("/repos/x/pulls/1/reviews",self.source.calls)
        self.assertEqual(os.stat(self.path).st_mode&0o777,0o600)
    def test_fast_forward_dedup_and_closed_pr(self):
        self.run_once();self.source.history=[c(3),*self.source.history];self.source.compare={"status":"ahead","ahead_by":1,"behind_by":0,"total_commits":1,"commits":[c(3)]}
        self.source.prs=[p(1,"closed",updated="later")];self.source.calls=[]
        r=self.run_once();self.assertEqual(r["snapshot"]["crew"]["avery-stone"]["commits"],2)
        self.assertFalse(any("/commits?sha=" in x for x in self.source.calls))
        self.assertIn("/repos/x/pulls/1/reviews",self.source.calls)
        self.source.calls=[];self.run_once()
        self.assertNotIn("/repos/x/pulls/1/reviews",self.source.calls)
    def test_force_push_and_closed_review_reconciliation(self):
        self.run_once();self.source.history=[c(9)];self.source.compare={"status":"diverged"}
        self.source.prs=[p(1,"closed",updated="new")];self.source.reviews=[]
        r=self.run_once();self.assertEqual(r["snapshot"]["crew"]["avery-stone"]["commits"],1)
        self.source.reviews=[{"state":"COMMENTED","submitted_at":"later","user":u("mira-wren")}]
        r=self.run_once(FULL_INTERVAL);self.assertEqual(r["snapshot"]["crew"]["mira-wren"]["reviewed"],1)
    def test_failed_full_backoff_and_last_known_good(self):
        self.run_once();saved=self.path.read_bytes();self.source.broken=True
        r=self.run_once(FULL_INTERVAL);self.assertEqual(r["status"],"collection_failed")
        self.assertEqual(saved,self.path.read_bytes());self.source.calls=[]
        r=self.run_once();self.assertEqual(r["status"],"collection_failed");self.assertEqual(self.source.calls,[])
        self.source.broken=False;r=self.run_once(FULL_RETRY);self.assertEqual(r["status"],"collected_dry_run")
    def test_inventory_mismatch_and_pr_cap(self):
        self.run_once();saved=self.path.read_bytes();self.source.repos[0]["id"]=2
        self.assertEqual(self.run_once()["status"],"inventory_unverified");self.assertEqual(saved,self.path.read_bytes())
        self.source.repos[0]["id"]=1;self.source.prs=[p(1,head=5)];self.source.prcommits=[c(i) for i in range(250)]
        self.assertEqual(self.run_once()["failure_kind"],"pr_commit_cap");self.assertEqual(saved,self.path.read_bytes())
    def test_open_pr_commit_map_requires_exact_reported_head(self):
        self.run_once();saved=self.path.read_bytes()
        self.source.prs=[p(1,head=9)];self.source.prcommits=[c(3),c(2)]
        r=self.run_once();self.assertEqual(r["status"],"collection_failed")
        self.assertEqual(r["failure_kind"],"unexpected_api_shape")
        self.assertEqual(saved,self.path.read_bytes())
    def test_observed_pr_disappearance_fails_closed(self):
        self.run_once();saved=self.path.read_bytes();self.source.prs=[]
        r=self.run_once();self.assertEqual(r["status"],"collection_failed")
        self.assertEqual(saved,self.path.read_bytes())
        r=self.run_once(FULL_INTERVAL);self.assertEqual(r["status"],"collection_failed")
        self.assertEqual(saved,self.path.read_bytes())
    def test_seeded_full_retry_floor(self):
        write_private(self.path.with_name(self.path.name+".attempt"),{"retry_at":self.t+FULL_RETRY})
        r=self.run_once();self.assertEqual(r["failure_kind"],"collector_backoff")
        self.assertEqual(r["retry_after_seconds"],FULL_RETRY-120)
        self.assertEqual(self.source.calls,[]);self.assertFalse(self.path.exists())
        self.assertEqual(self.run_once(FULL_RETRY)["status"],"collected_dry_run")
    def test_bad_compare_reconciles(self):
        self.run_once();self.source.history=[c(9),c(2)]
        self.source.compare={"status":"ahead","ahead_by":2,"behind_by":0,"total_commits":2,"commits":[c(9)]}
        self.source.calls=[];r=self.run_once();self.assertEqual(r["status"],"collected_dry_run")
        self.assertTrue(any("/commits?sha=" in x for x in self.source.calls))
if __name__=="__main__":unittest.main()

