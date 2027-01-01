import { avatarData, orgLogo } from './avatars.mjs';
import { handleAggregateUpload, UPLOAD_PATH } from './upload.mjs';
import { FRESHNESS_KV_KEY, FRESHNESS_PATH, handleFreshnessHeartbeat, isFreshnessEnabled, resolveSnapshotFreshness } from './freshness.mjs';
// Public aggregate renderer and narrowly scoped signed publisher.
// No GitHub credentials or private repository details in this Worker.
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
const metricIcon = (kind,x,y) => {
  const common='fill="none" stroke="#b9c6d7" stroke-width="1.35" stroke-linecap="round" stroke-linejoin="round"';
  const shapes={
    commits:'<path d="M1 7h4m4 0h4"/><circle cx="7" cy="7" r="2"/>',
    opened:'<circle cx="3" cy="3" r="1.6"/><circle cx="3" cy="11" r="1.6"/><circle cx="11" cy="4" r="1.6"/><path d="M3 4.6v4.8m8-3.8v1.5a4 4 0 0 1-4 4"/>',
    reviewed:'<rect x="2" y="2" width="10" height="10" rx="2"/><path d="m4.5 7 1.6 1.6 3.4-3.4"/>'
  };
  return `<g transform="translate(${x},${y})" ${common}>${shapes[kind]}</g>`;
};
export function render(data) {
  const width=800,h=442,cardW=184,cardH=163,gap=10;
  const max=Math.max(1,...data.rows.map(r=>r.total));
  const sum=data.rows.reduce((total,r)=>total+r.total,0);
  const scope=data.scope==='public_only'?'PUBLIC ORGANIZATION REPOSITORIES':'PUBLIC + PRIVATE ORGANIZATION TOTALS';
  const stamp=data.observedAt?data.observedAt.replace('T',' ').replace('Z',' UTC'):data.asOf+' (UTC day)';
  const status=data.stale?'STALE SNAPSHOT':'SNAPSHOT';
  const defs=data.rows.map((r,i)=>`<linearGradient id="frame${i}" x1="0" y1="0" x2="1" y2="1"><stop stop-color="${r.color}" stop-opacity=".64"/><stop offset=".4" stop-color="#576473" stop-opacity=".58"/><stop offset="1" stop-color="${r.color}" stop-opacity=".17"/></linearGradient><radialGradient id="orb${i}"><stop stop-color="${r.color}" stop-opacity=".25"/><stop offset="1" stop-color="${r.color}" stop-opacity="0"/></radialGradient><clipPath id="avatar${i}"><circle cx="35" cy="35" r="24"/></clipPath><clipPath id="tile${i}"><rect width="184" height="163" rx="14"/></clipPath>`).join('');
  const rows=data.rows.map((r,i)=>{
    const first=i<4, col=first?i:i-4, n=first?4:3;
    const x=(width-(n*cardW+(n-1)*gap))/2+col*(cardW+gap);
    const y=76+(first?0:cardH+gap);
    const initials=r.name.split(' ').map(v=>v[0]).slice(0,2).join('');
    const bar=Math.round(r.total/max*158);
    const role=r.role||(r.login==='adrian-linden'?'Lead':'');
    const metrics=[['commits','COMMITS',r.commits],['opened','OPENED',r.opened],['reviewed','REVIEWS',r.reviewed]];
    const cells=metrics.map(([kind,label,count],j)=>{
      const cx=13+j*53;
      return `<g transform="translate(${cx},111)"><rect width="51" height="40" rx="7" fill="#171e28" stroke="#485567" stroke-opacity=".48"/><text x="25.5" y="12" font-size="7.2" font-weight="650" fill="#b8c7d8" letter-spacing=".1" text-anchor="middle">${label}</text>${metricIcon(kind,5,20)}<text x="33" y="30" font-size="10.4" font-family="ui-monospace,Consolas,monospace" fill="#eff4fb" font-weight="700" text-anchor="middle">${count}</text></g>`;
    }).join('');
    const avatar=avatarData[r.login];
    return `<g transform="translate(${x},${y})"><g class="entry" style="animation-delay:${i*.08}s">
      <title>${esc(r.name)}, rank ${r.rank}: ${r.total} total, ${r.commits} commits, ${r.opened} pull requests opened, ${r.reviewed} reviewed</title>
      <g clip-path="url(#tile${i})">
        <rect width="184" height="163" fill="url(#tilefill)"/>
        <ellipse cx="30" cy="0" rx="120" ry="76" fill="url(#orb${i})"/>
        <path d="M-30-5 57-5l38 52H8Z" fill="${r.color}" opacity=".035"/>
        <path d="M182 5 151 5l-20 28h-30" fill="none" stroke="${r.color}" stroke-opacity=".16"/>
      </g>
      <rect width="184" height="163" rx="14" fill="none" stroke="url(#frame${i})"/>
      <path d="M15 1h62" stroke="${r.color}" opacity=".48" stroke-linecap="round" class="gleam" style="animation-delay:${i*.16}s"/>
      <circle cx="35" cy="35" r="27" fill="#141b23" stroke="${r.color}" stroke-opacity=".75"/>
      <circle cx="35" cy="35" r="24" fill="${r.color}" fill-opacity=".2"/>
      <text x="35" y="39" font-size="12" font-weight="800" text-anchor="middle" fill="${r.color}">${esc(initials)}</text>
      ${avatar?`<image x="11" y="11" width="48" height="48" href="${avatar}" clip-path="url(#avatar${i})"/>`:''}
      <rect x="147" y="10" width="27" height="16" rx="8" fill="${r.color}" fill-opacity=".14" stroke="${r.color}" stroke-opacity=".28"/>
      <text x="160.5" y="21" font-size="9" font-weight="750" text-anchor="middle" fill="${r.color}">#${r.rank}</text>
      <text x="70" y="39" font-size="12.1" font-weight="700" fill="#f3f5fa">${esc(r.name)}</text>
      <text x="70" y="53" font-size="9" fill="#a5b5c6">${esc(role||'Crew')}</text>
      <path d="M13 69h158" stroke="#637186" opacity=".24"/>
      <text x="13" y="80" font-size="8" font-weight="650" letter-spacing="1" fill="#a3b3c6">TOTAL ACTIVITY</text>
      <text x="13" y="98" font-size="20" font-family="ui-monospace,Consolas,monospace" font-weight="800" fill="${r.color}">${r.total}</text>
      <g transform="translate(145,80)"><path d="M0 8l8-8 8 8-8 8Z" fill="${r.color}" fill-opacity=".12" stroke="${r.color}" stroke-opacity=".54"/><path d="m4 8 4-4 4 4-4 4Z" fill="${r.color}" opacity=".65"/></g>
      <rect x="13" y="103" width="158" height="2.5" rx="1.25" fill="#384353"/>
      <rect x="13" y="103" width="${bar}" height="2.5" rx="1.25" fill="${r.color}"/>
      ${cells}
    </g></g>`;
  }).join('');
  return `<svg xmlns="http://www.w3.org/2000/svg" role="img" aria-labelledby="title desc" width="${width}" height="${h}" viewBox="0 0 ${width} ${h}">
    <title id="title">Sandbagged Fleets activity ledger</title>
    <desc id="desc">Organization activity: commits, pull requests opened and pull requests reviewed. ${esc(scope)}; ${esc(status)} ${esc(stamp)}. ${sum} recorded activity events.</desc>
    <defs>
      <linearGradient id="base" x1="0" y1="0" x2="1" y2="1"><stop stop-color="#232c36"/><stop offset=".44" stop-color="#141b24"/><stop offset="1" stop-color="#181822"/></linearGradient>
      <linearGradient id="tilefill" x1="0" y1="0" x2="1" y2="1"><stop stop-color="#293441"/><stop offset=".43" stop-color="#202733"/><stop offset="1" stop-color="#191f2b"/></linearGradient>
      <linearGradient id="jewel" x1="0" y1="0" x2="1" y2="1"><stop stop-color="#b9f4ed"/><stop offset=".45" stop-color="#8fc9f5"/><stop offset="1" stop-color="#c3a4ec"/></linearGradient>
      <radialGradient id="aura"><stop stop-color="#61bed3" stop-opacity=".19"/><stop offset="1" stop-color="#61bed3" stop-opacity="0"/></radialGradient>
      <clipPath id="frame"><rect width="800" height="442" rx="20"/></clipPath>
      ${defs}
    </defs>
    <style>@keyframes enter{0%{opacity:0;transform:translateY(7px)}100%{opacity:1;transform:translateY(0)}} @keyframes glint{0%,100%{opacity:.48}45%{opacity:.83}} @media (prefers-reduced-motion:no-preference){.entry{animation:enter .65s cubic-bezier(.2,.8,.2,1) 1 both}.gleam{animation:glint 3.8s ease-in-out 1 both}} @media (prefers-reduced-motion:reduce){.entry,.gleam{animation:none}}</style>
    <g clip-path="url(#frame)">
      <rect width="800" height="442" fill="url(#base)"/>
      <ellipse cx="220" cy="12" rx="350" ry="150" fill="url(#aura)"/>
      <path d="M570 0 675 68h125M623 0 710 68h90M674 0 764 68h36" fill="none" stroke="#8dcbe7" stroke-opacity=".09"/>
      <path d="M0 .8h800" stroke="url(#jewel)" opacity=".7"/>
      <g font-family="system-ui,Segoe UI,sans-serif">
        <g transform="translate(20,13)">
          <rect width="47" height="47" rx="13" fill="#253746" stroke="#80d2e4" stroke-opacity=".45"/>
          <clipPath id="org-logo-clip"><rect x="3" y="3" width="41" height="41" rx="10"/></clipPath>
          <image x="3" y="3" width="41" height="41" href="${orgLogo}" clip-path="url(#org-logo-clip)"/>
        </g>
        <text x="80" y="27" font-size="10" letter-spacing="2.1" font-weight="750" fill="#9edce8">SANDBAGGED FLEETS</text>
        <text x="80" y="49" font-size="22" font-weight="750" fill="#f6f7fb">Activity ledger</text>
        <rect x="605" y="13" width="175" height="47" rx="13" fill="#283747" stroke="#84c2d1" stroke-opacity=".4"/>
        <text x="617" y="29" font-size="9" font-weight="700" letter-spacing=".7" fill="#b3c8d6">RECORDED ACTIVITY</text>
        <text x="768" y="48" text-anchor="end" font-size="18" font-family="ui-monospace,Consolas,monospace" font-weight="750" fill="#c6f5ec">${sum}</text>
        ${rows}
        <circle cx="24" cy="426" r="3" fill="${data.stale?'#fbbf24':'#8de0c9'}"/>
        <text x="34" y="429" font-size="9.5" fill="#adc1d5">${data.stale?"Update delayed":"Last updated"}</text>
        <text x="777" y="429" text-anchor="end" font-size="9.5" fill="${data.stale?'#fbbf24':'#adc1d5'}">${esc(stamp)}</text>
      </g>
    </g>
    <rect x=".5" y=".5" width="799" height="441" rx="19.5" stroke="#53616f" stroke-opacity=".70" fill="none"/>
  </svg>`;
}
const headers = {'X-Content-Type-Options':'nosniff','Content-Security-Policy':"default-src 'none'; img-src data:; style-src 'unsafe-inline'; sandbox", 'Cache-Control':'public, max-age=60'};
export default {
  async fetch(request, env) {
    const path = new URL(request.url).pathname;
    if (path === UPLOAD_PATH) return handleAggregateUpload(request, env);
    if (path === FRESHNESS_PATH) return handleFreshnessHeartbeat(request, env);
    if (request.method !== 'GET') return new Response('Method not allowed',{status:405,headers:{Allow:'GET','Cache-Control':'no-store'}});
    if (path !== '/leaderboard.svg' && path !== '/leaderboard.json') return new Response('Not found',{status:404});
    try {
      const raw = await env.LEADERBOARD_KV.get('published-crew-snapshot-v2');
      if (typeof raw !== 'string' || raw.length > 16384) throw Error('Invalid snapshot');
      const snapshot = JSON.parse(raw);
      const data = validate(snapshot);
      let resolved = data;
      if (isFreshnessEnabled(env)) {
        try {
          const freshnessRaw = await env.LEADERBOARD_KV.get(FRESHNESS_KV_KEY);
          resolved = await resolveSnapshotFreshness({ snapshot, data, freshnessRaw });
        } catch {
          resolved = data;
        }
      }
      return new Response(path.endsWith('.svg') ? render(resolved) : JSON.stringify(resolved), {
        headers:{...headers,'Content-Type':path.endsWith('.svg')?'image/svg+xml; charset=utf-8':'application/json; charset=utf-8'}
      });
    } catch {
      return new Response('Leaderboard snapshot unavailable', {status:503,headers:{'Cache-Control':'no-store','Content-Type':'text/plain'}});
    }
  }
};
