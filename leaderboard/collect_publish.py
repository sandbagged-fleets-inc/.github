#!/usr/bin/env python3
"""One-shot owner-reviewed collector/publisher. No authentication setup or retries."""
import argparse, contextlib, hashlib, importlib.util, json, os, re, subprocess
from pathlib import Path
from collector import collect_once
from publisher import make_publisher, private_bytes, exclusive_run, RateLimited
from incremental import Incremental, POLL_INTERVAL

def verify_cli_viewer(gh_path):
    # No token file reads or token environment overrides. Existing host gh auth only.
    for key in ('GH_TOKEN','GITHUB_TOKEN','GH_ENTERPRISE_TOKEN','GITHUB_ENTERPRISE_TOKEN','ORG_STATS_TOKEN','GH_DEBUG'):
        os.environ.pop(key,None)
    os.environ['GH_HOST']='github.com';os.environ['GH_PROMPT_DISABLED']='1';os.environ['GH_NO_UPDATE_NOTIFIER']='1'
    gh_path=Path(gh_path)
    if not gh_path.is_absolute() or gh_path.name!='gh' or not gh_path.is_file() or not os.access(gh_path,os.X_OK):return False
    os.environ['PATH']=str(gh_path.parent)+os.pathsep+os.environ.get('PATH','')
    result=subprocess.run([str(gh_path),'api','--hostname','github.com','user','--jq','.login'],capture_output=True,text=True,check=True,timeout=10)
    return result.stdout.strip().lower()=='adrian-linden'

def main(argv=None,*,verify_viewer=verify_cli_viewer,publisher_factory=make_publisher):
    p=argparse.ArgumentParser(description='Publish aggregate from independently authorized reviewed source')
    p.add_argument('--reviewed-source',required=True,type=Path);p.add_argument('--source-sha256',required=True)
    p.add_argument('--inventory',required=True,type=Path);p.add_argument('--endpoint',required=True);p.add_argument('--secret-file',required=True,type=Path)
    p.add_argument('--gh-cli',required=True,type=Path);p.add_argument('--lock-file',required=True,type=Path)
    p.add_argument('--cache-file',type=Path)
    p.add_argument('--confirm-owner-context',action='store_true');p.add_argument('--confirm-approved-public-aggregate',action='store_true')
    a=p.parse_args(argv)
    if not (a.confirm_owner_context and a.confirm_approved_public_aggregate):print('{"status":"authorization_required"}');return 2
    try:
        interval=POLL_INTERVAL if a.cache_file else 3600
        with exclusive_run(a.lock_file,min_interval_seconds=interval):
            if not re.fullmatch(r'[a-f0-9]{64}',a.source_sha256) or a.reviewed_source.stat().st_size>2_000_000:raise ValueError()
            raw=a.reviewed_source.read_bytes()
            if hashlib.sha256(raw).hexdigest()!=a.source_sha256:raise ValueError()
            inventory=json.loads(private_bytes(a.inventory,65536))
            if type(inventory) is not list or not inventory or len(inventory)!=len(set(inventory)) or any(type(x) is not int or x<=0 for x in inventory):raise ValueError()
            if verify_viewer(a.gh_cli) is not True:raise ValueError()
            publish=publisher_factory(endpoint=a.endpoint,secret_file=a.secret_file)
            spec=importlib.util.spec_from_file_location('reviewed_aggregate_source',a.reviewed_source)
            if spec is None:raise ValueError()
            module=importlib.util.module_from_spec(spec)
            with open(os.devnull,'w',encoding='utf-8') as sink, contextlib.redirect_stdout(sink), contextlib.redirect_stderr(sink):
                exec(compile(raw,str(a.reviewed_source),'exec'),module.__dict__)
                if not hasattr(module,'USE_GH_CLI'):raise ValueError()
                module.USE_GH_CLI=True
                source=Incremental(module,a.cache_file) if a.cache_file else module
                result=collect_once(source,owner_authorized=True,expected_repo_ids=inventory,publisher=publish,publish_authorized=True)
    except RateLimited:
        print(json.dumps({'status':'retry_later','retry_floor_seconds':interval}));return 1
    except BlockingIOError:
        print('{"status":"collector_busy"}');return 1
    except Exception:
        print('{"status":"source_or_inventory_unverified"}');return 2
    status = {'status': result.get('status', 'collection_failed')}
    if result.get('status') == 'collection_failed':
        if result.get('failure_stage') in ('inventory', 'contributions', 'snapshot'):
            status['failure_stage'] = result['failure_stage']
        if result.get('failure_kind') in ('github_api_request', 'github_api_response', 'pr_commit_cap', 'unexpected_api_shape', 'collector_backoff', 'unknown'):
            status['failure_kind'] = result['failure_kind']
    print(json.dumps(status))
    return 0 if result.get('status')=='published' else 1
if __name__=='__main__':raise SystemExit(main())

