"""Trusted host only. Sends only validated crew aggregate, with an owner-managed secret."""
import json, os, re, ssl, stat, hashlib, hmac, fcntl, contextlib, ipaddress, time
from datetime import datetime, timezone
from urllib.parse import urlsplit
from urllib.request import Request, build_opener, HTTPSHandler, HTTPRedirectHandler, ProxyHandler
from urllib.error import HTTPError
from collector import LOGINS, COUNTS, SCOPE, KEY, MAX_COUNT
MAX_BYTES=8192
SECRET_RE=re.compile(r"[A-Za-z0-9_-]{43,128}")

class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self,*args,**kwargs): return None

def private_bytes(filename, max_bytes):
    path=os.path.abspath(os.fspath(filename)); parent=os.path.dirname(path)
    ds=os.lstat(parent)
    if os.path.realpath(parent)!=parent or not stat.S_ISDIR(ds.st_mode) or ds.st_uid!=os.getuid() or ds.st_mode&0o077: raise ValueError('private file required')
    fd=os.open(path,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK)
    try:
        st=os.fstat(fd)
        if not stat.S_ISREG(st.st_mode) or st.st_uid!=os.getuid() or st.st_mode&0o077 or st.st_nlink!=1 or st.st_size>max_bytes: raise ValueError('private file required')
        with os.fdopen(fd,'rb',closefd=False) as f: raw=f.read(max_bytes+1)
        if len(raw)>max_bytes: raise ValueError('private file too large')
        return raw
    finally: os.close(fd)

def validate_endpoint(endpoint):
    u=urlsplit(endpoint)
    if u.scheme!='https' or not u.hostname or u.username or u.password or u.port not in (None,443) or u.path!='/api/aggregate' or u.query or u.fragment or not re.fullmatch(r'[a-zA-Z0-9-]+(?:\.[a-zA-Z0-9-]+)+',u.hostname): raise ValueError('fixed HTTPS aggregate endpoint required')
    try:ipaddress.ip_address(u.hostname)
    except ValueError:return endpoint
    raise ValueError('fixed DNS hostname required')

def validate_snapshot(raw,now=None):
    if not isinstance(raw,str) or len(raw.encode('utf-8'))>MAX_BYTES: raise ValueError('invalid aggregate')
    data=json.loads(raw); now=now or datetime.now(timezone.utc)
    if type(data) is not dict or set(data)!={'version','scope','as_of','observed_at','crew'} or type(data['version']) is not int or data['version']!=2 or data['scope']!=SCOPE or type(data['crew']) is not dict or set(data['crew'])!=LOGINS: raise ValueError('invalid aggregate')
    stamp=data['observed_at']; dt=datetime.strptime(stamp,'%Y-%m-%dT%H:%M:%SZ').replace(tzinfo=timezone.utc)
    if dt.strftime('%Y-%m-%dT%H:%M:%SZ')!=stamp or data['as_of']!=stamp[:10] or dt>now or (now-dt).total_seconds()>900: raise ValueError('invalid observation')
    for row in data['crew'].values():
        if type(row) is not dict or set(row)!=set(COUNTS) or not all(type(v) is int and 0<=v<=MAX_COUNT for v in row.values()): raise ValueError('invalid counts')
    return data, json.dumps(data,separators=(',',':'),sort_keys=True).encode('utf-8')

def make_publisher(*,endpoint,secret_file,opener=None,clock=lambda:datetime.now(timezone.utc)):
    endpoint=validate_endpoint(endpoint)
    # No proxy or redirect, and normal verified HTTPS. Endpoint is fixed at construction.
    client=opener or build_opener(ProxyHandler({}),NoRedirect(),HTTPSHandler(context=ssl.create_default_context()))
    def publish(key,serialized_aggregate):
        if key!=KEY:return False
        try:
            data,body=validate_snapshot(serialized_aggregate,clock()); secret=private_bytes(secret_file,256).decode('ascii').strip()
            if not SECRET_RE.fullmatch(secret):return False
            stamp=str(int(clock().timestamp()))
            signature=hmac.new(secret.encode('ascii'),stamp.encode('ascii')+b'\n'+body,hashlib.sha256).hexdigest()
            request=Request(endpoint,data=body,headers={'Content-Type':'application/json','User-Agent':'sandbagged-fleets-activity-collector/1.0','X-Leaderboard-Timestamp':stamp,'X-Leaderboard-Signature':signature},method='POST')
            with client.open(request,timeout=15) as r:
                if not 200<=r.status<300:return False
                raw=r.read(1025)
                if len(raw)>1024:return False
                ack=json.loads(raw)
                return type(ack) is dict and set(ack)=={'status','observed_at'} and ack['status'] in ('accepted','already_current') and ack['observed_at']==data['observed_at']
        except HTTPError as error:
            print(json.dumps({"publication_http_status":error.code}))
            return False
        except Exception:
            # Do not log exception details or headers; no retries on ambiguity.
            return False
    return publish


class RateLimited(Exception): pass

@contextlib.contextmanager
def exclusive_run(filename,min_interval_seconds=0,clock=time.time):
    # Owner-only stable lock path; one collector process across timer/manual runs.
    path=os.path.abspath(os.fspath(filename));parent=os.path.dirname(path);ds=os.lstat(parent)
    if os.path.realpath(parent)!=parent or not stat.S_ISDIR(ds.st_mode) or ds.st_uid!=os.getuid() or ds.st_mode&0o077:raise ValueError('private lock required')
    fd=os.open(path,os.O_CREAT|os.O_RDWR|os.O_NOFOLLOW|os.O_NONBLOCK,0o600)
    try:
        st=os.fstat(fd)
        if not stat.S_ISREG(st.st_mode) or st.st_uid!=os.getuid() or st.st_mode&0o077 or st.st_nlink!=1:raise ValueError('private lock required')
        fcntl.flock(fd,fcntl.LOCK_EX|fcntl.LOCK_NB)
        if min_interval_seconds>0:
            raw=os.read(fd,65)
            if raw and (len(raw)>64 or not re.fullmatch(rb'[0-9]+',raw)):raise ValueError('invalid local attempt marker')
            now=int(clock())
            if raw and now-int(raw)<min_interval_seconds:raise RateLimited()
            os.lseek(fd,0,os.SEEK_SET);os.ftruncate(fd,0);os.write(fd,str(now).encode('ascii'));os.fsync(fd)
        yield
    finally:os.close(fd)
