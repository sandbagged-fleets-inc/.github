import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

class DryRunTest(unittest.TestCase):
    def test_explicit_verified_synthetic_source_only(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d)
            source=root/"source.py"
            source.write_text('''ORG="sandbagged-fleets-inc"
print("private-debug-noise")
def all_org_repos():
    return [{"id":17,"name":"private-secret","private":True,"owner":{"login":ORG}}]
def contributions(repos, *, private, allowed):
    print("private-diagnostic")
    return {"kyroxova":{"commits":1,"opened":2,"reviewed":3,"repos":["private-secret"]}}
''',encoding='utf-8')
            inventory=root/"inventory.json"
            inventory.write_text("[17]",encoding='utf-8')
            args=[sys.executable, str(Path(__file__).parent/"collect_dry_run.py"),
                  "--reviewed-source",str(source),"--source-sha256",hashlib.sha256(source.read_bytes()).hexdigest(),
                  "--inventory",str(inventory)]
            run=subprocess.run(args,capture_output=True,text=True,check=False)
            self.assertEqual(run.returncode,2)
            self.assertEqual(json.loads(run.stdout),{"status":"authorization_required"})
            run=subprocess.run(args+["--confirm-owner-context"],capture_output=True,text=True,check=False)
            self.assertEqual(run.returncode,0)
            self.assertEqual(run.stderr,"")
            data=json.loads(run.stdout)
            self.assertEqual(data["crew"]["kyroxova"],{"commits":1,"opened":2,"reviewed":3})
            for forbidden in ["private-secret","private-diagnostic","private-debug-noise"]:
                self.assertNotIn(forbidden,run.stdout)
            source.write_text(source.read_text()+"\n# changed",encoding='utf-8')
            run=subprocess.run(args+["--confirm-owner-context"],capture_output=True,text=True,check=False)
            self.assertEqual(run.returncode,2)
            self.assertEqual(json.loads(run.stdout),{"status":"source_or_inventory_unverified"})
if __name__=="__main__":
    unittest.main()
