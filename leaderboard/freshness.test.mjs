import { test } from 'node:test';
import assert from 'node:assert/strict';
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
  const kv = makeKv({ 'approved-crew-snapshot': JSON.stringify(snapshot) });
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
  assert.equal(kv.store.get('approved-crew-snapshot'), JSON.stringify(snapshot));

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
    const kv = makeKv({ 'approved-crew-snapshot': JSON.stringify(snapshot) });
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
  const kv = makeKv({ 'approved-crew-snapshot': JSON.stringify(snapshot) });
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
  const kv = makeKv({ 'approved-crew-snapshot': JSON.stringify(snapshot) });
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
