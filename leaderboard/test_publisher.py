import io, json, os, tempfile, unittest, hashlib, hmac, contextlib
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import patch, Mock
from collector import LOGINS, SCOPE, KEY
from publisher import make_publisher, validate_endpoint, exclusive_run, RateLimited
from collect_publish import main, verify_cli_viewer
NOW=datetime(2026,12,25,5,0,tzinfo=timezone.utc)
SNAP={'version':2,'scope':SCOPE,'as_of':'2026-12-25','observed_at':'2026-12-25T05:00:00Z','crew':{l:{'commits':1,'opened':0,'reviewed':2} for l in LOGINS}}
class Reply(io.BytesIO):
    status=200
    def __enter__(self):return self
    def __exit__(self,*args):self.close()
class Opener:
    def __init__(self,ack):self.ack=ack;self.requests=[]
    def open(self,req,timeout):self.requests.append((req,timeout));return Reply(json.dumps(self.ack).encode())
class PublisherTests(unittest.TestCase):
    def setUp(self):self.temp=tempfile.TemporaryDirectory();self.dir=Path(self.temp.name);self.secret=self.dir/'secret';self.secret.write_text('x'*43);self.secret.chmod(0o600)
    def tearDown(self):self.temp.cleanup()
    def test_scoped_upload_and_exact_ack(self):
        opener=Opener({'status':'accepted','observed_at':SNAP['observed_at']});publish=make_publisher(endpoint='https://fixture.invalid/api/aggregate',secret_file=self.secret,opener=opener,clock=lambda:NOW)
        self.assertTrue(publish(KEY,json.dumps(SNAP)));req,_=opener.requests[0];self.assertEqual(req.get_method(),'POST');self.assertEqual(json.loads(req.data),SNAP);self.assertIsNone(req.get_header('Authorization'));stamp=req.get_header('X-leaderboard-timestamp');sig=req.get_header('X-leaderboard-signature');self.assertEqual(sig,hmac.new(('x'*43).encode(),stamp.encode()+b'\n'+req.data,hashlib.sha256).hexdigest())
        self.assertFalse(publish(KEY,json.dumps({**SNAP,'private_repo':1})));self.assertEqual(len(opener.requests),1)
        opener.ack={'status':'accepted','observed_at':'wrong'};self.assertFalse(publish(KEY,json.dumps(SNAP)))
        self.secret.chmod(0o644);self.assertFalse(publish(KEY,json.dumps(SNAP)));self.assertEqual(len(opener.requests),2)
    def test_endpoint_rejects_redirectable_or_non_https_shape(self):
        for url in ['http://fixture.invalid/api/aggregate','https://user@fixture.invalid/api/aggregate','https://fixture.invalid/other','https://fixture.invalid/api/aggregate?x=y']:
            with self.assertRaises(ValueError):validate_endpoint(url)
    def test_source_pin_inventory_and_cli_optin(self):
        source=self.dir/'reviewed.py';source.write_text("ORG='sandbagged-fleets-inc'\nUSE_GH_CLI=False\ndef all_org_repos():\n assert USE_GH_CLI\n return [{'id':7,'owner':{'login':ORG},'private':True}]\ndef contributions(repos,private,allowed):\n assert USE_GH_CLI and private\n return {}\n")
        inventory=self.dir/'inventory';inventory.write_text('[7]');inventory.chmod(0o600)
        args=['--reviewed-source',str(source),'--source-sha256',hashlib.sha256(source.read_bytes()).hexdigest(),'--inventory',str(inventory),'--endpoint','https://fixture.invalid/api/aggregate','--secret-file',str(self.secret),'--gh-cli',str(self.dir/'gh'),'--lock-file',str(self.dir/'lock'),'--confirm-owner-context','--confirm-approved-public-aggregate']
        sent=[];factory=lambda **kw:lambda k,v:sent.append((k,json.loads(v))) or True
        with contextlib.redirect_stdout(io.StringIO()):self.assertEqual(main(args,verify_viewer=lambda _:True,publisher_factory=factory),0);self.assertEqual(main(args,verify_viewer=lambda _:False,publisher_factory=factory),1)
        args[args.index('--lock-file')+1]=str(self.dir/'lock2')
        with contextlib.redirect_stdout(io.StringIO()):self.assertEqual(main(args,verify_viewer=lambda _:False,publisher_factory=factory),2)
        self.assertEqual(len(sent),1);self.assertEqual(set(sent[0][1]),set(SNAP));self.assertNotIn('id',sent[0][1]);inventory.write_text('[8]');args[args.index('--lock-file')+1]=str(self.dir/'lock3')
        with contextlib.redirect_stdout(io.StringIO()):self.assertEqual(main(args,verify_viewer=lambda _:True,publisher_factory=factory),1)
        self.assertEqual(len(sent),1)
    def test_cli_viewer_uses_fixed_read_only_call_without_overrides(self):
        gh=self.dir/'gh';gh.write_text('fixture');gh.chmod(0o700)
        with patch.dict(os.environ,{'GH_TOKEN':'fixture-not-real'},clear=False),patch('collect_publish.subprocess.run',return_value=Mock(stdout='adrian-linden\n')) as run:
            self.assertTrue(verify_cli_viewer(gh));self.assertNotIn('GH_TOKEN',os.environ);self.assertEqual(run.call_args.args[0],[str(gh),'api','--hostname','github.com','user','--jq','.login'])
        with patch('collect_publish.subprocess.run',return_value=Mock(stdout='wrong\n')):self.assertFalse(verify_cli_viewer(gh))
    def test_single_publisher_lock(self):
        lock=self.dir/'lock'
        with exclusive_run(lock):
            with self.assertRaises(BlockingIOError):
                with exclusive_run(lock):pass
        rate=self.dir/'rate'
        with exclusive_run(rate,3600,clock=lambda:10000):pass
        with self.assertRaises(RateLimited):
            with exclusive_run(rate,3600,clock=lambda:10001):pass
        with exclusive_run(rate,3600,clock=lambda:13600):pass
if __name__=='__main__':unittest.main()
