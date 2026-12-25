// Read-only renderer. The publisher uses Cloudflare's authenticated KV interface.
// No GitHub credential, private repository data, or write endpoint belongs here.
const roster = Object.freeze({
  kyroxova: ['Kyro', '#93c5fd'],
  'adrian-linden': ['Adrian Linden', '#22d3ee'],
  'julian-valedev': ['Julian Vale', '#fbbf24'],
  'ellis-briar': ['Ellis Briar', '#34d399'],
  'mira-wren': ['Mira Wren', '#c4b5fd'],
  'theo-marlowe': ['Theo Marlowe', '#fb7185'],
  'avery-stone': ['Avery Stone', '#a5b4fc']
});
const counts = ['commits', 'opened', 'reviewed'];
const scopes = new Set(['public_only', 'public_and_private_organization_repositories']);
const esc = s => String(s).replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&apos;'}[c]));
function object(value) {
  return value !== null && typeof value === 'object' && !Array.isArray(value);
}
function exact(value, fields) {
  return object(value) && Object.keys(value).every(k => fields.includes(k)) &&
    fields.every(k => Object.hasOwn(value, k));
}
export function validate(snapshot, now = Date.now()) {
  const versioned = snapshot?.version === 2;
  const fields = versioned ? ['version','scope','as_of','observed_at','crew'] : ['scope','as_of','crew'];
  if (!exact(snapshot, fields) || !scopes.has(snapshot.scope) ||
      typeof snapshot.as_of !== 'string' || !/^\d{4}-\d{2}-\d{2}$/.test(snapshot.as_of) ||
      !object(snapshot.crew)) throw Error('Snapshot invalid');
  const day = Date.parse(snapshot.as_of + 'T00:00:00Z');
  if (!Number.isFinite(day) || new Date(day).toISOString().slice(0,10) !== snapshot.as_of ||
      day > now) throw Error('Snapshot invalid');
  let observedAt = null;
  if (versioned) {
    if (typeof snapshot.observed_at !== 'string' ||
        !/^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$/.test(snapshot.observed_at)) throw Error('Snapshot invalid');
    const observed = Date.parse(snapshot.observed_at);
    if (!Number.isFinite(observed) || new Date(observed).toISOString().replace('.000Z','Z') !== snapshot.observed_at ||
        snapshot.observed_at.slice(0,10) !== snapshot.as_of || observed > now) throw Error('Snapshot invalid');
    observedAt = snapshot.observed_at;
  }
  if (!exact(snapshot.crew, Object.keys(roster))) throw Error('Snapshot scope invalid');
  const ranked = Object.entries(roster).map(([login,[name,color]]) => {
    const supplied = snapshot.crew[login];
    if (!exact(supplied, counts) || !counts.every(k => Number.isSafeInteger(supplied[k]) &&
        supplied[k] >= 0 && supplied[k] <= 100000000)) throw Error('Snapshot invalid');
    const {commits,opened,reviewed} = supplied;
    return {login,name,color,commits,opened,reviewed,total:commits+opened+reviewed};
  }).sort((a,b)=>b.total-a.total || a.login.localeCompare(b.login));
  const rankedRows = ranked.map((r,i)=>({...r,rank:i+1,role:r.login==='kyroxova'?'Maintainer':null}));
  const rows = [rankedRows.find(r=>r.login==='kyroxova'), ...rankedRows.filter(r=>r.login!=='kyroxova')];
  return {scope:snapshot.scope, asOf:snapshot.as_of, observedAt,
    stale:observedAt ? now-Date.parse(observedAt)>=7200000 : now-day>=172800000,
    rows};
}
export function render(data) {
  const width=720, h=134+data.rows.length*48;
  const max=Math.max(1,...data.rows.map(r=>r.total));
  const sum=data.rows.reduce((total,r)=>total+r.total,0);
  const num=n=>String(n);
  const scope=data.scope==='public_only'?'PUBLIC REPOSITORIES':'PUBLIC + PRIVATE ORG TOTALS';
  const stamp=data.observedAt?data.observedAt.replace('T',' ').replace('Z',' UTC'):data.asOf+' (UTC day)';
  const status=data.stale?'STALE SNAPSHOT':'SNAPSHOT';
  const rows=data.rows.map((r,i)=>{
    const y=94+i*48;
    const maintainer=r.login==='kyroxova';
    const initials=r.name.split(' ').map(v=>v[0]).slice(0,2).join('');
    const bar=Math.round(r.total/max*138);
    return `<g transform="translate(0,${y})">
      <rect x="14" y="0" width="692" height="43" rx="11" fill="url(#row)" stroke="${maintainer?'#506177':'#303744'}" stroke-opacity=".75"/>
      <path d="M24 7h2v28h-2" fill="${r.color}" opacity=".75"/>
      <text x="38" y="25" font-size="12" fill="#aab4c6" text-anchor="middle">${r.rank}</text>
      <rect x="57" y="7" width="29" height="29" rx="9" fill="${r.color}" fill-opacity=".13" stroke="${r.color}" stroke-opacity=".5"/>
      <path d="M62 14 l9 -4 10 4" stroke="${r.color}" stroke-opacity=".35" fill="none"/>
      <text x="71.5" y="25.5" font-size="11" font-weight="800" text-anchor="middle" fill="${r.color}">${esc(initials)}</text>
      <text x="96" y="17" fill="#f3f5fa" font-size="13" font-weight="650">${esc(r.name)}${maintainer?' · Maintainer':''}</text>
      <rect x="96" y="27" width="138" height="3" rx="1.5" fill="#344053"/>
      <rect x="96" y="27" width="${bar}" height="3" rx="1.5" fill="${r.color}"/>
      <circle cx="${96+bar}" cy="28.5" r="1.7" fill="${r.color}" opacity="${bar>0?1:0}"/>
      <g text-anchor="end" font-family="ui-monospace,SFMono-Regular,Consolas,monospace" font-size="12">
        <text x="354" y="26" fill="#d2d9e7">${num(r.commits)}</text>
        <text x="453" y="26" fill="#d2d9e7">${num(r.opened)}</text>
        <text x="552" y="26" fill="#d2d9e7">${num(r.reviewed)}</text>
        <rect x="569" y="7" width="124" height="29" rx="9" fill="${r.color}" fill-opacity=".08" stroke="${r.color}" stroke-opacity=".25"/>
        <text x="683" y="26" fill="${r.color}" font-weight="750">${num(r.total)}</text>
      </g>
    </g>`;
  }).join('');
  return `<svg xmlns="http://www.w3.org/2000/svg" role="img" aria-labelledby="title desc" width="${width}" height="${h}" viewBox="0 0 ${width} ${h}">
  <title id="title">Sandbagged Fleets activity ledger</title>
  <desc id="desc">Organization contributions: commits, pull requests opened, and pull requests reviewed. ${esc(scope)}. ${esc(status)} ${esc(stamp)}. ${sum} recorded activity events.</desc>
  <defs>
    <linearGradient id="bg" x1="0" y1="0" x2="1" y2="1"><stop stop-color="#1c242e"/><stop offset=".45" stop-color="#141922"/><stop offset="1" stop-color="#101319"/></linearGradient>
    <linearGradient id="row" x1="0" y1="0" x2="1" y2="1"><stop stop-color="#29313c"/><stop offset=".55" stop-color="#1a2029"/><stop offset="1" stop-color="#191e27"/></linearGradient>
    <linearGradient id="jewel" x1="0" y1="0" x2="1" y2="1"><stop stop-color="#d5f2fe"/><stop offset=".37" stop-color="#6bd6df"/><stop offset=".73" stop-color="#8886e8"/><stop offset="1" stop-color="#e7acdd"/></linearGradient>
    <radialGradient id="glow"><stop stop-color="#6dc9e6" stop-opacity=".17"/><stop offset="1" stop-color="#6dc9e6" stop-opacity="0"/></radialGradient>
    <clipPath id="card"><rect width="720" height="${h}" rx="19"/></clipPath>
  </defs>
  <g clip-path="url(#card)">
    <rect width="720" height="${h}" fill="url(#bg)"/>
    <ellipse cx="110" cy="5" rx="275" ry="105" fill="url(#glow)"/>
    <path d="M0 0H720V1H0Z" fill="url(#jewel)" opacity=".65"/>
    <path d="M512 0L620 69H720M563 0L663 64H720M609 0L701 58H720" stroke="#9dd5e7" stroke-opacity=".08" fill="none"/>
    <g font-family="system-ui,Segoe UI,sans-serif">
      <g transform="translate(20,16)">
        <rect width="44" height="44" rx="12" fill="#253743" stroke="#8fe7ef" stroke-opacity=".45"/>
        <path d="M22 5l15 9v16l-15 9-15-9V14Z" fill="url(#jewel)" fill-opacity=".30" stroke="url(#jewel)" stroke-width="1.3"/>
        <path d="M7 14l15 9 15-9M22 23v16M14 18l8-5 8 5" fill="none" stroke="url(#jewel)" stroke-width="1.2"/>
        <circle cx="22" cy="13" r="2" fill="#d5f2fe"/>
      </g>
      <text x="77" y="30" font-size="10" font-weight="700" letter-spacing="2.1" fill="#91d8e1">SANDBAGGED FLEETS</text>
      <text x="77" y="51" font-size="21" font-weight="750" fill="#f8faff">Activity ledger</text>
      <g transform="translate(510,15)">
        <rect width="191" height="46" rx="12" fill="#26313b" stroke="#6ca0b3" stroke-opacity=".45"/>
        <text x="12" y="16" font-size="9" font-weight="700" letter-spacing=".8" fill="#a2b6c8">RECORDED ACTIVITY</text>
        <text x="179" y="35" text-anchor="end" font-size="19" font-family="ui-monospace,Consolas,monospace" font-weight="750" fill="#c9f6f2">${num(sum)}</text>
      </g>
      <g text-anchor="end" font-size="10" font-weight="650" letter-spacing=".5" fill="#9eafc4">
        <text x="354" y="83">COMMITS</text><text x="453" y="83">PR OPENED</text><text x="552" y="83">PR REVIEWED</text><text x="683" y="83">TOTAL</text>
      </g>
      <text x="25" y="83" font-size="10" font-weight="650" letter-spacing=".6" fill="#9eafc4">RANK / CREW</text>
      ${rows}
      <circle cx="25" cy="${h-25}" r="3.5" fill="${data.stale?'#fbbf24':'#7fd9c5'}"/>
      <text x="36" y="${h-22}" fill="#b5c2d1" font-size="10">${esc(scope)}</text>
      <text x="695" y="${h-22}" text-anchor="end" fill="${data.stale?'#fbbf24':'#aebcd0'}" font-size="10">${esc(status)} · ${esc(stamp)}</text>
      <text x="24" y="${h-7}" fill="#8293a8" font-size="9">Organization activity counts, not GitHub profile contribution totals.</text>
    </g>
  </g>
  <rect x=".5" y=".5" width="719" height="${h-1}" rx="18.5" fill="none" stroke="#53616f" stroke-opacity=".75"/>
</svg>`;
}
const headers = {'X-Content-Type-Options':'nosniff','Content-Security-Policy':"default-src 'none'; sandbox", 'Cache-Control':'public, max-age=60'};
export default {
  async fetch(request, env) {
    const path = new URL(request.url).pathname;
    if (request.method !== 'GET') return new Response('Method not allowed',{status:405,headers:{Allow:'GET','Cache-Control':'no-store'}});
    if (path !== '/leaderboard.svg' && path !== '/leaderboard.json') return new Response('Not found',{status:404});
    try {
      const raw = await env.LEADERBOARD_KV.get('approved-crew-snapshot');
      if (typeof raw !== 'string' || raw.length > 16384) throw Error('Invalid snapshot');
      const data = validate(JSON.parse(raw));
      return new Response(path.endsWith('.svg') ? render(data) : JSON.stringify(data), {
        headers:{...headers,'Content-Type':path.endsWith('.svg')?'image/svg+xml; charset=utf-8':'application/json; charset=utf-8'}
      });
    } catch {
      return new Response('Leaderboard snapshot unavailable', {status:503,headers:{'Cache-Control':'no-store','Content-Type':'text/plain'}});
    }
  }
};
