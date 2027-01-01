// Dedicated aggregate-only route; no GitHub or general management access.
export const UPLOAD_PATH='/api/aggregate';
const KEY='published-crew-snapshot-v2';
const LOGINS=['kyroxova','adrian-linden','julian-valedev','ellis-briar','mira-wren','theo-marlowe','avery-stone'];
const COUNTS=['commits','opened','reviewed'];
const MAX_BYTES=8192;
const MAX_UPLOAD_AGE=15*60*1000;
const SECRET=/^[A-Za-z0-9_-]{43,128}$/;
const exact=(o,keys)=>o!==null&&typeof o==='object'&&!Array.isArray(o)&&Object.keys(o).length===keys.length&&keys.every(k=>Object.hasOwn(o,k));
const response=(status,body)=>new Response(JSON.stringify(body),{status,headers:{'Content-Type':'application/json; charset=utf-8','Cache-Control':'no-store','X-Content-Type-Options':'nosniff'}});
function normalize(value,now=Date.now()){
  if(!exact(value,['version','scope','as_of','observed_at','crew'])||value.version!==2||value.scope!=='public_and_private_organization_repositories'||!exact(value.crew,LOGINS))throw Error('invalid');
  const stamp=value.observed_at;
  if(typeof stamp!=='string'||!/^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$/.test(stamp))throw Error('invalid');
  const ms=Date.parse(stamp);
  if(!Number.isFinite(ms)||new Date(ms).toISOString().replace('.000Z','Z')!==stamp||value.as_of!==stamp.slice(0,10)||ms>now||now-ms>MAX_UPLOAD_AGE)throw Error('invalid');
  const crewMap=new Map(Object.entries(value.crew));
  const crew=Object.fromEntries(LOGINS.map(l=>{const r=crewMap.get(l);if(!exact(r,COUNTS)||!COUNTS.every(k=>Number.isSafeInteger(r[k])&&r[k]>=0&&r[k]<=100000000))throw Error('invalid');return [l,Object.fromEntries(COUNTS.map(k=>[k,r[k]]))];}));
  return {version:2,scope:value.scope,as_of:value.as_of,observed_at:stamp,crew};
}
function authHeaders(request,env,now=Date.now()){
  const secret=env.LEADERBOARD_UPLOAD_SECRET,stamp=request.headers.get('x-leaderboard-timestamp')||'',signature=request.headers.get('x-leaderboard-signature')||'';
  if(typeof secret!=='string'||!SECRET.test(secret)||!/^\d{10}$/.test(stamp)||!(/^[a-f0-9]{64}$/).test(signature))return null;
  const age=now-Number(stamp)*1000;if(age< -15000||age>120000)return null;
  return {secret,stamp,signature};
}
async function verifySignature(auth,body){
  const enc=new TextEncoder(),prefix=enc.encode(auth.stamp+'\n'),signed=new Uint8Array(prefix.length+body.length);signed.set(prefix);signed.set(body,prefix.length);
  const key=await crypto.subtle.importKey('raw',enc.encode(auth.secret),{name:'HMAC',hash:'SHA-256'},false,['verify']);
  const signature=Uint8Array.from(auth.signature.match(/../g),s=>parseInt(s,16));
  return crypto.subtle.verify('HMAC',key,signature,signed);
}
async function readBounded(request){
  const len=request.headers.get('content-length');if(len!==null&&(!/^\d+$/.test(len)||Number(len)>MAX_BYTES))throw Error('large');
  if((request.headers.get('content-type')||'').split(';')[0].trim().toLowerCase()!=='application/json'||!request.body)throw Error('invalid');
  const reader=request.body.getReader();const chunks=[];let size=0;
  try{while(true){const {done,value}=await reader.read();if(done)break;size+=value.byteLength;if(size>MAX_BYTES){await reader.cancel();throw Error('large');}chunks.push(value);}}finally{reader.releaseLock();}
  const bytes=new Uint8Array(size);let offset=0;for(const c of chunks){bytes.set(c,offset);offset+=c.byteLength;}
  return bytes;
}
// Existing KV is the single fixed snapshot key. No management/API credentials.
// The one approved publisher is serialized locally. KV is eventually consistent;
// this compare is not a distributed CAS, so no other writers are permitted.
export async function handleAggregateUpload(request,env){
  const url=new URL(request.url);
  if(url.pathname!==UPLOAD_PATH||url.search)return response(404,{error:'not_found'});
  if(request.method!=='POST')return response(405,{error:'method_not_allowed'});
  const auth=authHeaders(request,env);if(!auth)return response(401,{error:'unauthorized'});
  let bytes;
  try{bytes=await readBounded(request);}
  catch{return response(400,{error:'invalid_aggregate'});}
  try{if(!authHeaders(request,env)||!await verifySignature(auth,bytes))return response(401,{error:'unauthorized'});}
  catch{return response(401,{error:'unauthorized'});}
  let value;
  try{value=normalize(JSON.parse(new TextDecoder('utf-8',{fatal:true,ignoreBOM:false}).decode(bytes)));}
  catch{return response(400,{error:'invalid_aggregate'});}
  try{
    const raw=JSON.stringify(value),old=await env.LEADERBOARD_KV.get(KEY);
    if(old!==null){
      const prev=JSON.parse(old);
      // A legacy date-only record can transition only to the same or newer UTC date.
      if(prev.version===2){
        if(typeof prev.observed_at!=='string'||!Number.isFinite(Date.parse(prev.observed_at)))throw Error('existing snapshot invalid');
        const canonical=JSON.stringify(normalize(prev,Date.parse(prev.observed_at)));
        if(prev.observed_at>value.observed_at)return response(409,{error:'non_monotonic_snapshot'});
        if(prev.observed_at===value.observed_at){
          // Canonicalize prior JSON independent of property ordering; allow exact retry only.
          return canonical===raw?response(200,{status:'already_current',observed_at:value.observed_at}):response(409,{error:'non_monotonic_snapshot'});
        }
      }else{
        if(!exact(prev,['scope','as_of','crew'])||!['public_only','public_and_private_organization_repositories'].includes(prev.scope)||
           typeof prev.as_of!=='string'||!/^\d{4}-\d{2}-\d{2}$/.test(prev.as_of)||!exact(prev.crew,LOGINS)||
           !LOGINS.every(l=>exact(prev.crew[l],COUNTS)&&COUNTS.every(k=>Number.isSafeInteger(prev.crew[l][k])&&prev.crew[l][k]>=0&&prev.crew[l][k]<=100000000)))throw Error('existing snapshot invalid');
        const day=Date.parse(prev.as_of+'T00:00:00Z');if(!Number.isFinite(day)||new Date(day).toISOString().slice(0,10)!==prev.as_of)throw Error('existing snapshot invalid');
        if(prev.as_of>value.as_of)return response(409,{error:'non_monotonic_snapshot'});
      }
    }
    await env.LEADERBOARD_KV.put(KEY,raw);
    return response(200,{status:'accepted',observed_at:value.observed_at});
  }catch{return response(503,{error:'publication_unconfirmed'});}
}
