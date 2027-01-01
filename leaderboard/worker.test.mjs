import {test} from 'node:test';
import assert from 'node:assert/strict';
import worker, {validate,render} from './worker.mjs';
const logins=['kyroxova','adrian-linden','julian-valedev','ellis-briar','mira-wren','theo-marlowe','avery-stone'];
const make = () => ({scope:'public_and_private_organization_repositories',as_of:'2026-01-01',crew:Object.fromEntries(logins.map((l,i)=>[l,{commits:i,opened:i,reviewed:i}]))});
test('rank, sum, exact roster and stale indicator',()=>{
  const data=validate(make(),Date.parse('2026-01-04'));
  assert.equal(data.rows[0].login,'kyroxova');
  assert.equal(data.rows[0].role,'Maintainer');
  assert.equal(data.rows[0].rank,7);
  assert.equal(data.rows[1].login,'avery-stone');
  assert.equal(data.rows[1].total,18);
  assert.equal(data.rows[1].rank,1);
  assert.equal(data.rows.length,7);
  assert.equal(data.stale,true);
  assert.match(render(data),/Update delayed/);
  assert.match(render(data),/Maintainer/);
});
test('invalid dates, negative counts, missing member, extra data and unsupported scope fail closed',()=>{
  for (const mutate of [
    s=>s.as_of='2026-02-31',s=>s.crew.kyroxova.commits=-1,
    s=>delete s.crew.kyroxova,s=>s.crew.unknown={commits:0,opened:0,reviewed:0},
    s=>s.crew.kyroxova.repo='private-secret',s=>s.scope='all_github'
  ]) {const s=make(); mutate(s); assert.throws(()=>validate(s,Date.parse('2026-03-03')));}
});
test('read-only endpoints use one fixed key; unknown requests do not read KV',async()=>{
  let reads=0;
  const env={LEADERBOARD_KV:{get:async key=>{reads++;assert.equal(key,'published-crew-snapshot-v2');return JSON.stringify({...make(),as_of:'2025-01-01'});}}};
  let r=await worker.fetch(new Request('https://example.test/leaderboard.svg?key=private'),env);
  assert.equal(r.status,200);assert.match(r.headers.get('content-type'),/image\/svg\+xml/);
  assert.match(await r.text(),/<svg/);
  r=await worker.fetch(new Request('https://example.test/leaderboard.json'),env);
  assert.equal(r.status,200);assert.equal((await r.json()).rows.length,7);
  assert.equal((await worker.fetch(new Request('https://example.test/leaderboard.svg',{method:'POST'}),env)).status,405);
  assert.equal((await worker.fetch(new Request('https://example.test/other'),env)).status,404);
  assert.equal(reads,2);
});
test('unavailable or malformed data never publish raw content or fabricate zero counts',async()=>{
  for (const source of [null,'not-json private-secret',JSON.stringify({...make(),private:'private-secret'})]){
    const r=await worker.fetch(new Request('https://example.test/leaderboard.json'),{LEADERBOARD_KV:{get:async()=>source}});
    assert.equal(r.status,503);assert.equal(await r.text(),'Leaderboard snapshot unavailable');
  }
});
test('explicit observed timestamp: display actual UTC, fail on mismatch and stale after two hours',()=>{
  const s={...make(),version:2,observed_at:'2026-01-01T02:03:04Z'};
  let data=validate(s,Date.parse('2026-01-01T03:03:04Z'));
  assert.equal(data.stale,false);
  assert.match(render(data),/2026-01-01 02:03:04 UTC/);
  data=validate(s,Date.parse('2026-01-01T04:03:04Z'));
  assert.equal(data.stale,true);
  assert.throws(()=>validate({...s,observed_at:'2026-01-02T02:03:04Z'},Date.parse('2026-01-03')));
});

test('higher or lower maintainer total never replaces actual global rank',()=>{
 const s=make(); s.crew.kyroxova.commits=1000;
 const data=validate(s,Date.parse('2026-01-04'));
 assert.equal(data.rows[0].login,'kyroxova');
 assert.equal(data.rows[0].rank,1);
 assert.equal(data.rows[0].total,1000);
 assert.equal(data.rows[1].rank,2);
 assert.ok(data.rows.slice(1).every((row,i,arr)=>i===0||arr[i-1].total>=row.total));
});
test('grid embeds exactly seven approved avatar data URIs and has reduced-motion/static fallback',()=>{
  const svg=render(validate(make(),Date.parse('2026-01-04')));
  const urls=[...svg.matchAll(/<image[^>]+ href="([^"]+)"/g)].map(m=>m[1]);
  assert.equal(urls.length,8);
  assert.ok(urls.every(url=>url.startsWith('data:image/jpeg;base64,')));
  assert.equal(new Set(urls).size,8);
  assert.match(svg,/prefers-reduced-motion:reduce/);
  assert.match(svg,/animation:none/);
  assert.match(svg,/opacity="\.48"/);
  assert.ok(!svg.includes('<script'));
  assert.ok(svg.length<80000);
  assert.ok(svg.includes('translate(17,76)'));
  assert.ok(svg.includes('translate(114,249)'));
});

test('upload route rejects unauthenticated writes without touching storage',async()=>{
  let accessed=false;
  const env={LEADERBOARD_KV:{get:async()=>{accessed=true;},put:async()=>{accessed=true;}}};
  const r=await worker.fetch(new Request('https://fixture.invalid/api/aggregate',{method:'POST',body:'{}'}),env);
  assert.equal(r.status,401); assert.equal(accessed,false);
});
