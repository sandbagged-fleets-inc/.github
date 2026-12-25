"""Private host-only incremental collector; verified inventory remains in collect_once."""
import os, json, time, tempfile, stat, re
from pathlib import Path
from publisher import private_bytes
from collector import LOGINS
FULL_INTERVAL=6*3600
FULL_RETRY=3600
POLL_INTERVAL=120
MAX_CACHE=64*1024*1024
SHA=re.compile(r"[0-9a-f]{40}")
STATES={"APPROVED","CHANGES_REQUESTED","COMMENTED","DISMISSED"}

def fail():
    raise RuntimeError("Expected list API response")

def sha(value):
    if not isinstance(value,str) or not SHA.fullmatch(value): fail()
    return value

def user(value):
    if not isinstance(value,dict) or value.get("type")!="User": return None
    login=value.get("login","")
    return login.lower() if isinstance(login,str) and login.lower() in LOGINS else None

def commit_map(rows):
    result={}
    for row in rows:
        if not isinstance(row,dict): fail()
        key=sha(row.get("sha"))
        author=user(row.get("author"))
        if key in result and result[key]!=author: fail()
        result[key]=author
    return result

def valid_map(value):
    if type(value) is not dict: fail()
    for k,v in value.items():
        sha(k)
        if v is not None and v not in LOGINS: fail()

def valid_cache(value):
    if type(value) is not dict or set(value)!={"version","full_at","repos"} or value["version"]!=1: fail()
    if type(value["full_at"]) is not int or value["full_at"]<=0 or type(value["repos"]) is not dict: fail()
    for key,row in value["repos"].items():
        if not key.isdecimal() or type(row) is not dict or set(row)!={"head","commits","prs"}: fail()
        sha(row["head"]); valid_map(row["commits"])
        if row["head"] not in row["commits"] or type(row["prs"]) is not dict: fail()
        for number,pr in row["prs"].items():
            if not number.isdecimal() or type(pr) is not dict or set(pr)!={"fingerprint","author","reviewers","commits"}: fail()
            fp=pr["fingerprint"]
            if type(fp) is not list or len(fp)!=5 or fp[0] not in {"open","closed"}: fail()
            if not isinstance(fp[1],str) or not fp[1]: fail()
            sha(fp[2]); sha(fp[3])
            if fp[4] is not None and fp[4] not in LOGINS: fail()
            if pr["author"]!=fp[4] or type(pr["reviewers"]) is not list or any(x not in LOGINS for x in pr["reviewers"]) or len(set(pr["reviewers"]))!=len(pr["reviewers"]): fail()
            valid_map(pr["commits"])
            if fp[0]=="closed" and pr["commits"]: fail()
            if fp[0]=="open" and pr["commits"] and fp[2] not in pr["commits"]: fail()
    return value

def write_private(path,value):
    path=Path(path).absolute()
    p=path.parent; st=p.lstat()
    if p.resolve()!=p or not stat.S_ISDIR(st.st_mode) or st.st_uid!=os.getuid() or st.st_mode&0o077: fail()
    raw=json.dumps(value,separators=(",",":"),sort_keys=True).encode()
    if len(raw)>MAX_CACHE: fail()
    fd,temp=tempfile.mkstemp(dir=p,prefix=".crew-")
    try:
        with os.fdopen(fd,"wb") as stream:
            stream.write(raw);stream.flush();os.fsync(stream.fileno())
        os.replace(temp,path)
        dfd=os.open(p,os.O_RDONLY|os.O_DIRECTORY)
        try: os.fsync(dfd)
        finally: os.close(dfd)
    finally:
        if os.path.exists(temp): os.unlink(temp)

def read_private(path):
    try: return json.loads(private_bytes(path,MAX_CACHE))
    except FileNotFoundError: return None

class Incremental:
    """Wrap pinned source. Lock the enclosing run; each result is all-or-nothing."""
    def __init__(self,source,cache_file,clock=time.time):
        self.source=source;self.ORG=source.ORG;self.path=Path(cache_file);self.clock=clock
        self.attempt=self.path.with_name(self.path.name+".attempt")
        self.retry_after=0
    def all_org_repos(self):
        now=int(self.clock())
        attempt=read_private(self.attempt)
        if attempt is not None:
            if type(attempt) is not dict or set(attempt)!={"retry_at"} or type(attempt["retry_at"]) is not int: fail()
            if now<attempt["retry_at"]:
                self.retry_after=attempt["retry_at"]-now
                raise RuntimeError("collector_backoff")
        return self.source.all_org_repos()
    def _history(self,ep,head):
        # Reconciliation of a rewritten history is a full-scan operation too.
        write_private(self.attempt,{"retry_at":int(self.clock())+FULL_RETRY})
        result=commit_map(self.source.pages(ep+"/commits?sha="+head,private=True))
        if head not in result: fail()
        return result
    def _default(self,ep,old,full):
        latest=self.source.get(ep+"/commits?per_page=1",private=True)
        if type(latest) is not list or len(latest)!=1: fail()
        head=sha(latest[0].get("sha"))
        if not full and old and old["head"]==head: return head,old["commits"]
        # Fast-forward changes need only new commits. A bounded compare is sufficient
        # only if the response proves completeness; otherwise reconcile pinned history.
        if not full and old:
            response=self.source.get(ep+"/compare/"+old["head"]+"..."+head,private=True)
            if isinstance(response,dict) and response.get("status")=="ahead":
                items=response.get("commits"); ahead=response.get("ahead_by")
                if type(items) is list and type(ahead) is int and 0<ahead<250 and ahead==len(items)==response.get("total_commits") and response.get("behind_by")==0:
                    delta=commit_map(items)
                    if len(delta)==ahead and head in delta and not set(delta).intersection(old["commits"]):
                        return head,{**old["commits"],**delta}
        return head,self._history(ep,head)
    def _reviews(self,ep):
        return sorted({login for review in self.source.pages(ep+"/reviews",private=True)
                       if review.get("state") in STATES and review.get("submitted_at")
                       and (login:=user(review.get("user"))) is not None})
    def _prs(self,ep,old,full):
        fresh={}
        for pr in self.source.pages(ep+"/pulls?state=all",private=True):
            number=pr.get("number")
            if type(number) is not int or number<=0 or str(number) in fresh: fail()
            key=str(number);state=pr.get("state");updated=pr.get("updated_at")
            if state not in {"open","closed"} or not isinstance(updated,str) or not updated: fail()
            author=user(pr.get("user"))
            fp=[state,updated,sha(pr.get("head",{}).get("sha")),sha(pr.get("base",{}).get("sha")),author]
            prior=old.get(key)
            route=ep+"/pulls/"+key
            reviews=self._reviews(route) if full or prior is None or state=="open" or prior["fingerprint"]!=fp else prior["reviewers"]
            commits={}
            if state=="open":
                if not full and prior and prior["fingerprint"][:1]==["open"] and prior["fingerprint"][2:4]==fp[2:4]:
                    commits=prior["commits"]
                else:
                    rows=list(self.source.pages(route+"/commits",private=True))
                    if len(rows)>=250:
                        raise RuntimeError("Open PR commit list reaches API cap; previous snapshot preserved")
                    commits=commit_map(rows)
                    if commits and fp[2] not in commits: fail()
            fresh[key]={"fingerprint":fp,"author":author,"reviewers":reviews,"commits":commits}
        if not set(old).issubset(fresh): fail()
        return fresh
    def contributions(self,repos,*,private=False,allowed=None):
        if private is not True or allowed!=LOGINS: fail()
        now=int(self.clock())
        attempt=read_private(self.attempt)
        if attempt is not None:
            if type(attempt) is not dict or set(attempt)!={"retry_at"} or type(attempt["retry_at"]) is not int: fail()
            if now<attempt["retry_at"]:
                self.retry_after=attempt["retry_at"]-now
                raise RuntimeError("collector_backoff")
        cached=read_private(self.path)
        if cached is not None: valid_cache(cached)
        full=cached is None or now-cached["full_at"]>=FULL_INTERVAL or now<cached["full_at"]
        # Persist the retry fence before fetching any repository data. A stopped
        # process cannot immediately start another full scan on the next wake.
        write_private(self.attempt,{"retry_at":now+(FULL_RETRY if full else POLL_INTERVAL)})
        old=cached["repos"] if cached else {}
        new={}; stats={login:{"commits":0,"opened":0,"reviewed":0} for login in LOGINS}
        for repo in repos:
            if repo.get("fork") or repo.get("name") in self.source.DEMO_REPOS: continue
            key=str(repo["id"]); prior=old.get(key)
            ep=self.source.repo_api(repo)
            head,commits=self._default(ep,prior,full)
            prs=self._prs(ep,prior["prs"] if prior else {},full)
            new[key]={"head":head,"commits":commits,"prs":prs}
            combined=dict(commits)
            for pr in prs.values():
                if pr["author"]: stats[pr["author"]]["opened"]+=1
                for reviewer in pr["reviewers"]: stats[reviewer]["reviewed"]+=1
                for s,login in pr["commits"].items():
                    if s not in combined: combined[s]=login
            for login in combined.values():
                if login: stats[login]["commits"]+=1
        value={"version":1,"full_at":now if full else cached["full_at"],"repos":new}
        valid_cache(value)
        write_private(self.path,value)
        write_private(self.attempt,{"retry_at":now+POLL_INTERVAL})
        return stats

