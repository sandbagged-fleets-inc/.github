import { test } from 'node:test';
import assert from 'node:assert/strict';
import crypto from 'node:crypto';
import worker, { validate, render } from './worker.mjs';
import bundledWorker from './dist/worker.js';
import {
  FRESHNESS_KV_KEY,
  canonicalAggregateHash,
  handleFreshnessHeartbeat,
  resolveSnapshotFreshness,
  sumSnapshotEvents,
} from './freshness.mjs';

const SECRET = 'test-freshness-secret-0123456789abcdefghijklmnopqrstuvwxyz';
const LOGINS = [
  'adrian-linden',
  'avery-stone',
  'ellis-briar',
  'julian-valedev',
  'kyroxova',
  'mira-wren',
  'theo-marlowe',
];

function makeSnapshot(overrides = {}) {
  return {
    version: 2,
    scope: 'public_and_private_organization_repositories',
    as_of: '2026-12-30',
    observed_at: '2026-12-30T10:00:00Z',
    crew: Object.fromEntries(
      LOGINS.map((login, i) => [login, { commits: i + 1, opened: i, reviewed: 1 }]),
    ),
    ...overrides,
  };
}

function makeKv(initial = {}) {
  const store = new Map(Object.entries(initial));
  const stats = { reads: 0, writes: 0, lastPutKey: null, lastPutOpts: null };
  return {
    store,
    stats,
    LEADERBOARD_KV: {
      async get(key) {
        stats.reads += 1;
        return store.has(key) ? store.get(key) : null;
      },
      async put(key, value, opts) {
        stats.writes += 1;
        stats.lastPutKey = key;
        stats.lastPutOpts = opts ?? null;
        store.set(key, value);
      },
    },
  };
}

async function makePayload(snapshot, collectedAt, overrides = {}) {
  return {
    schema_version: 1,
    org: 'sandbagged-fleets-inc',
    scope: 'public_and_private_organization_repositories',
    collected_at: collectedAt,
    as_of: snapshot.as_of,
    snapshot_hash: await canonicalAggregateHash(snapshot),
    total_events: sumSnapshotEvents(snapshot),
    freshness_ttl_seconds: 1200,
    ...overrides,
  };
}

function makePost(body, { token = SECRET, url = 'https://worker.example/freshness', contentType = 'application/json' } = {}) {
  const headers = { 'content-type': contentType };
  if (token !== null) headers.authorization = `Bearer ${token}`;
  return new Request(url, {
    method: 'POST',
    headers,
    body: typeof body === 'string' ? body : JSON.stringify(body),
  });
}

test('unchanged counts keep SVG and JSON fresh with authenticated heartbeat and stable markup', async () => {
  const snapshot = makeSnapshot({ observed_at: '2026-12-30T10:00:00Z' });
  const nowMs = Date.now();
  const collectedIso = new Date(nowMs - 30_000).toISOString();
  const expectedStamp = collectedIso.replace(/\.\d{3}Z$/, 'Z').replace('T', ' ').replace('Z', ' UTC');
  const kv = makeKv({ 'published-crew-snapshot-v2': JSON.stringify(snapshot) });
  const env = { LEADERBOARD_KV: kv.LEADERBOARD_KV, LEADERBOARD_FRESHNESS_SECRET: SECRET };

  // Without freshness signal, snapshot > 2h old shows Update delayed.
  const delayedBefore = await worker.fetch(new Request('https://worker.example/leaderboard.svg'), env);
  assert.equal(delayedBefore.status, 200);
  const delayedSvg = await delayedBefore.text();
  assert.match(delayedSvg, /Update delayed/);

  // Send valid authenticated freshness heartbeat matching unchanged snapshot.
  const payload = await makePayload(snapshot, collectedIso);
  const postRes = await worker.fetch(makePost(payload), env);
  assert.equal(postRes.status, 200);
  const postJson = await postRes.json();
  assert.equal(postJson.ok, true);
  assert.equal(kv.stats.lastPutKey, FRESHNESS_KV_KEY);
  assert.equal(kv.stats.lastPutOpts?.expirationTtl, 1200);
  // Snapshot key itself is never mutated.
  assert.equal(kv.store.get('published-crew-snapshot-v2'), JSON.stringify(snapshot));

  // SVG and JSON now report fresh with exact collected_at timestamp and stable markup.
  const svgRes = await worker.fetch(new Request('https://worker.example/leaderboard.svg'), env);
  assert.equal(svgRes.status, 200);
  const svg = await svgRes.text();
  assert.match(svg, /Last updated/);
  assert.ok(!svg.includes('Update delayed'));
  assert.ok(svg.includes(expectedStamp));
  assert.ok(svg.includes('#8de0c9'));
  assert.ok(svg.includes('width="800" height="442"'));
  assert.equal([...svg.matchAll(/<image[^>]+ href="data:image\/jpeg;base64,/g)].length, 8);
  assert.ok(!svg.includes('<script'));

  const jsonRes = await worker.fetch(new Request('https://worker.example/leaderboard.json'), env);
  assert.equal(jsonRes.status, 200);
  const json = await jsonRes.json();
  assert.equal(json.stale, false);
  assert.equal(json.observedAt, collectedIso.replace(/\.\d{3}Z$/, 'Z'));
  assert.equal(json.rows.length, 7);
});

test('bad, missing, short, or unset authentication returns 401 without touching KV', async () => {
  const snapshot = makeSnapshot();
  const payload = await makePayload(snapshot, new Date().toISOString());

  for (const [label, envSecret, reqToken] of [
    ['unset secret', undefined, SECRET],
    ['short secret', 'too-short', 'too-short'],
    ['missing header', SECRET, null],
    ['wrong token', SECRET, 'wrong-freshness-secret-0123456789abcdefghijklmnop'],
  ]) {
    const kv = makeKv({ 'published-crew-snapshot-v2': JSON.stringify(snapshot) });
    const env = { LEADERBOARD_KV: kv.LEADERBOARD_KV, LEADERBOARD_FRESHNESS_SECRET: envSecret };
    const res = await worker.fetch(makePost(payload, { token: reqToken }), env);
    assert.equal(res.status, 401, label);
    assert.equal(kv.stats.reads, 0, label);
    assert.equal(kv.stats.writes, 0, label);
  }
});

test('method, query string, content type, and body size boundaries fail closed', async () => {
  const kv = makeKv();
  const env = { LEADERBOARD_KV: kv.LEADERBOARD_KV, LEADERBOARD_FRESHNESS_SECRET: SECRET };

  assert.equal(
    (await worker.fetch(new Request('https://worker.example/freshness'), env)).status,
    405,
  );
  assert.equal(
    (await worker.fetch(makePost({}, { url: 'https://worker.example/freshness?foo=1' }), env)).status,
    404,
  );
  assert.equal(
    (await worker.fetch(makePost('{}', { contentType: 'text/plain' }), env)).status,
    400,
  );
  assert.equal(
    (await worker.fetch(makePost('x'.repeat(5000)), env)).status,
    400,
  );
  assert.equal(kv.stats.reads, 0);
  assert.equal(kv.stats.writes, 0);
});

test('hash mismatch and total_events mismatch are rejected on write and fail closed on read', async () => {
  const snapshot = makeSnapshot({ observed_at: '2026-12-30T08:00:00Z' });
  const nowMs = Date.parse('2026-12-30T15:00:00Z');
  const kv = makeKv({ 'published-crew-snapshot-v2': JSON.stringify(snapshot) });
  const env = { LEADERBOARD_KV: kv.LEADERBOARD_KV, LEADERBOARD_FRESHNESS_SECRET: SECRET };

  const badHash = await makePayload(snapshot, '2026-12-30T14:55:00Z', {
    snapshot_hash: '0'.repeat(64),
  });
  const badHashRes = await handleFreshnessHeartbeat(makePost(badHash), env, nowMs);
  assert.equal(badHashRes.status, 409);
  assert.equal(kv.stats.writes, 0);

  const badTotal = await makePayload(snapshot, '2026-12-30T14:55:00Z', {
    total_events: sumSnapshotEvents(snapshot) + 1,
  });
  const badTotalRes = await handleFreshnessHeartbeat(makePost(badTotal), env, nowMs);
  assert.equal(badTotalRes.status, 409);
  assert.equal(kv.stats.writes, 0);

  const data = validate(snapshot, nowMs);
  assert.equal(data.stale, true);
  for (const staleEntry of [badHash, badTotal]) {
    const resolved = await resolveSnapshotFreshness({
      snapshot,
      data,
      freshnessRaw: JSON.stringify(staleEntry),
      now: nowMs,
    });
    assert.deepEqual(resolved, data);
  }
});

test('stale, malformed, extra-key, future-skewed, and older heartbeats fall back safely', async () => {
  const snapshot = makeSnapshot({ observed_at: '2026-12-30T10:00:00Z' });
  const nowMs = Date.parse('2026-12-30T15:00:00Z');
  const data = validate(snapshot, nowMs);
  assert.equal(data.stale, true);

  const valid = await makePayload(snapshot, '2026-12-30T14:50:00Z');
  const cases = [
    null,
    'not-json',
    JSON.stringify({ ...valid, private_repo: 'secret' }),
    JSON.stringify({ ...valid, collected_at: '2026-12-30T14:00:00Z' }), // > 1200s TTL
    JSON.stringify({ ...valid, collected_at: '2026-12-30T15:05:00Z' }), // > 60s future skew
    JSON.stringify({ ...valid, collected_at: '2026-12-30T09:00:00Z' }), // older than snapshot.observed_at
  ];
  for (const raw of cases) {
    const resolved = await resolveSnapshotFreshness({
      snapshot,
      data,
      freshnessRaw: raw,
      now: nowMs,
    });
    assert.deepEqual(resolved, data);
  }
  assert.match(render(data), /Update delayed/);
});

test('bundled dist/worker.js handles POST /freshness and GET /leaderboard.svg identically', async () => {
  const snapshot = makeSnapshot({ observed_at: '2026-12-30T10:00:00Z' });
  const collectedIso = new Date(Date.now() - 15_000).toISOString();
  const kv = makeKv({ 'published-crew-snapshot-v2': JSON.stringify(snapshot) });
  const env = { LEADERBOARD_KV: kv.LEADERBOARD_KV, LEADERBOARD_FRESHNESS_SECRET: SECRET };

  const payload = await makePayload(snapshot, collectedIso);
  const postRes = await bundledWorker.fetch(makePost(payload), env);
  assert.equal(postRes.status, 200);

  const svgRes = await bundledWorker.fetch(new Request('https://worker.example/leaderboard.svg'), env);
  assert.equal(svgRes.status, 200);
  const svg = await svgRes.text();
  assert.match(svg, /Last updated/);
  assert.ok(!svg.includes('Update delayed'));
});

test('end-to-end changed-count upload via /api/aggregate, matching /freshness, UTC midnight crossing, and stale fallback', async () => {
  const uploadSecret = 'u'.repeat(48);
  const kv = makeKv();
  const env = {
    LEADERBOARD_KV: kv.LEADERBOARD_KV,
    LEADERBOARD_UPLOAD_SECRET: uploadSecret,
    LEADERBOARD_FRESHNESS_SECRET: SECRET,
  };
  const signUpload = (rawBody, tsSec) =>
    crypto.createHmac('sha256', uploadSecret).update(`${tsSec}\n${rawBody}`, 'utf8').digest('hex');

  const upload = async (snapshot) => {
    const rawBody = JSON.stringify(snapshot);
    const tsSec = String(Math.floor(Date.now() / 1000));
    return worker.fetch(
      new Request('https://worker.example/api/aggregate', {
        method: 'POST',
        headers: {
          'content-type': 'application/json',
          'x-leaderboard-timestamp': tsSec,
          'x-leaderboard-signature': signUpload(rawBody, tsSec),
        },
        body: rawBody,
      }),
      env,
    );
  };

  // 1. Initial changed snapshot uploaded via signed /api/aggregate.
  const nowUtc = new Date(Date.now() - 10_000).toISOString().replace(/\.\d{3}Z$/, 'Z');
  const snap1 = makeSnapshot({ as_of: nowUtc.slice(0, 10), observed_at: nowUtc });
  const r1 = await upload(snap1);
  assert.equal(r1.status, 200);
  const total1 = sumSnapshotEvents(snap1);

  const json1 = await (await worker.fetch(new Request('https://worker.example/leaderboard.json'), env)).json();
  assert.equal(json1.rows.reduce((s, r) => s + r.total, 0), total1);
  assert.equal(json1.stale, false);

  // 2. Changed counts flow: upload snap2 BEFORE matching /freshness -> renderer serves NEW counts.
  const laterUtc = new Date(Date.now() - 5_000).toISOString().replace(/\.\d{3}Z$/, 'Z');
  const snap2 = makeSnapshot({
    as_of: laterUtc.slice(0, 10),
    observed_at: laterUtc,
    crew: Object.fromEntries(
      LOGINS.map((login, i) => [login, { commits: i + 5, opened: i + 1, reviewed: 2 }]),
    ),
  });
  const total2 = sumSnapshotEvents(snap2);
  assert.ok(total2 > total1);

  // Freshness for snap2 BEFORE snap2 is uploaded MUST fail closed with 409 snapshot_mismatch.
  const prematurePayload = await makePayload(snap2, laterUtc);
  assert.equal((await worker.fetch(makePost(prematurePayload), env)).status, 409);

  // Once snap2 is uploaded, matching /freshness succeeds and SVG reflects new total.
  const r2 = await upload(snap2);
  assert.equal(r2.status, 200);
  assert.equal((await worker.fetch(makePost(prematurePayload), env)).status, 200);

  const svg2 = await (await worker.fetch(new Request('https://worker.example/leaderboard.svg'), env)).text();
  assert.ok(svg2.includes(`>${total2}</text>`));
  assert.match(svg2, /Last updated/);

  // 3. Quiet period crossing UTC midnight: snapshot as_of=2026-12-30, collected_at=2026-12-31T00:05:00Z.
  const preMidnightSnap = makeSnapshot({
    as_of: '2026-12-30',
    observed_at: '2026-12-30T21:00:00Z',
  });
  const midnightNow = Date.parse('2026-12-31T00:05:30Z');
  const midnightCollected = '2026-12-31T00:05:00Z';
  const midnightKv = makeKv({ 'published-crew-snapshot-v2': JSON.stringify(preMidnightSnap) });
  const midnightEnv = {
    LEADERBOARD_KV: midnightKv.LEADERBOARD_KV,
    LEADERBOARD_FRESHNESS_SECRET: SECRET,
  };
  const midnightPayload = await makePayload(preMidnightSnap, midnightCollected);
  const midnightPost = await handleFreshnessHeartbeat(makePost(midnightPayload), midnightEnv, midnightNow);
  assert.equal(midnightPost.status, 200);

  const preData = validate(preMidnightSnap, midnightNow);
  assert.equal(preData.stale, true); // > 3h since 21:00Z
  const midnightResolved = await resolveSnapshotFreshness({
    snapshot: preMidnightSnap,
    data: preData,
    freshnessRaw: midnightKv.store.get(FRESHNESS_KV_KEY),
    now: midnightNow,
  });
  assert.equal(midnightResolved.stale, false);
  assert.equal(midnightResolved.observedAt, '2026-12-31T00:05:00Z');
  const midnightSvg = render(midnightResolved);
  assert.match(midnightSvg, /Last updated/);
  assert.ok(midnightSvg.includes('2026-12-31 00:05:00 UTC'));

  // 4. After TTL expires (host offline), renderer retains last-good counts and reports Update delayed.
  const offlineResolved = await resolveSnapshotFreshness({
    snapshot: preMidnightSnap,
    data: preData,
    freshnessRaw: midnightKv.store.get(FRESHNESS_KV_KEY),
    now: Date.parse('2026-12-31T00:30:00Z'),
  });
  assert.equal(offlineResolved.stale, true);
  assert.equal(offlineResolved.observedAt, '2026-12-30T21:00:00Z');
  assert.match(render(offlineResolved), /Update delayed/);
});

test('E2E post-merge upload updates published-crew-snapshot-v2 atomically, handles duplicate idempotently, and serves via bundled worker', async () => {
  const uploadSecret = 'upload-secret-e2e-0123456789abcdefghijklmnopqrstuvwxyz';
  const nowSec = Math.floor(Date.now() / 1000);
  const obs1 = new Date((nowSec - 60) * 1000).toISOString().replace(/\.\d{3}Z$/, 'Z');
  const obs2 = new Date((nowSec - 10) * 1000).toISOString().replace(/\.\d{3}Z$/, 'Z');
  const baseSnap = makeSnapshot({
    as_of: obs1.slice(0, 10),
    observed_at: obs1,
  });
  const mergedCrew = Object.fromEntries(
    LOGINS.map((login, i) => [
      login,
      login === 'ellis-briar'
        ? { commits: i + 3, opened: i + 2, reviewed: 1 }
        : { commits: i + 1, opened: i, reviewed: 1 },
    ]),
  );
  const mergedSnap = makeSnapshot({
    as_of: obs2.slice(0, 10),
    observed_at: obs2,
    crew: mergedCrew,
  });
  const { LEADERBOARD_KV, store } = makeKv({
    'published-crew-snapshot-v2': JSON.stringify(baseSnap),
  });
  const env = {
    LEADERBOARD_KV,
    LEADERBOARD_UPLOAD_SECRET: uploadSecret,
    LEADERBOARD_FRESHNESS_SECRET: SECRET,
  };
  const makeUploadReq = (snap, tsSec) => {
    const rawBody = JSON.stringify(snap);
    const sig = crypto
      .createHmac('sha256', uploadSecret)
      .update(`${tsSec}\n${rawBody}`, 'utf8')
      .digest('hex');
    return new Request('https://worker.example/api/aggregate', {
      method: 'POST',
      headers: {
        'content-type': 'application/json',
        'x-leaderboard-timestamp': String(tsSec),
        'x-leaderboard-signature': sig,
      },
      body: rawBody,
    });
  };

  // 1. Post-merge signed upload updates the canonical KV key.
  const upload1 = await worker.fetch(makeUploadReq(mergedSnap, nowSec), env);
  assert.equal(upload1.status, 200);
  const stored1 = JSON.parse(store.get('published-crew-snapshot-v2'));
  assert.equal(stored1.crew['ellis-briar'].commits, mergedCrew['ellis-briar'].commits);
  assert.equal(stored1.crew['ellis-briar'].opened, mergedCrew['ellis-briar'].opened);

  // 2. Duplicate identical delivery is idempotent and does not double-count.
  const upload2 = await worker.fetch(makeUploadReq(mergedSnap, nowSec + 1), env);
  assert.equal(upload2.status, 200);
  const stored2 = JSON.parse(store.get('published-crew-snapshot-v2'));
  assert.equal(stored2.crew['ellis-briar'].commits, mergedCrew['ellis-briar'].commits);
  assert.equal(stored2.crew['ellis-briar'].opened, mergedCrew['ellis-briar'].opened);

  // 3. Bundled worker serves updated counts consistently on /leaderboard.json and /leaderboard.svg.
  const totalMerged = sumSnapshotEvents(mergedSnap);
  const jsonRes = await (
    await bundledWorker.fetch(new Request('https://worker.example/leaderboard.json'), env)
  ).json();
  assert.equal(jsonRes.rows.reduce((s, r) => s + r.total, 0), totalMerged);
  const svgRes = await (
    await bundledWorker.fetch(new Request('https://worker.example/leaderboard.svg'), env)
  ).text();
  assert.ok(svgRes.includes(`>${totalMerged}</text>`));
});
