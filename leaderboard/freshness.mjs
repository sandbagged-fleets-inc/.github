// Dedicated bounded, authenticated freshness heartbeat route.
// Separate from LEADERBOARD_UPLOAD_SECRET and published-crew-snapshot-v2.
export const FRESHNESS_PATH = '/freshness';
export const FRESHNESS_KV_KEY = 'approved-crew-freshness';
const SNAPSHOT_KV_KEY = 'published-crew-snapshot-v2';
const ORG = 'sandbagged-fleets-inc';
const SCOPE = 'public_and_private_organization_repositories';
const LOGINS = [
  'adrian-linden',
  'avery-stone',
  'ellis-briar',
  'julian-valedev',
  'kyroxova',
  'mira-wren',
  'theo-marlowe',
];
const COUNTS = ['commits', 'opened', 'reviewed'];
const FIELDS = [
  'schema_version',
  'org',
  'scope',
  'collected_at',
  'as_of',
  'snapshot_hash',
  'total_events',
  'freshness_ttl_seconds',
];
const MAX_FRESHNESS_BYTES = 4096;
const MAX_FUTURE_SKEW_MS = 60000;
const MAX_EFFECTIVE_TTL_SECONDS = 7200;
const MIN_TTL_SECONDS = 120;
const MAX_TTL_SECONDS = 86400;
const MAX_TOTAL_EVENTS = 700000000;
const SHA256_HEX = /^[0-9a-f]{64}$/;
const ISO_DATE = /^\d{4}-\d{2}-\d{2}$/;
const SECRET_RE = /^[A-Za-z0-9._~-]{32,256}$/;

const exact = (value, keys) =>
  value !== null &&
  typeof value === 'object' &&
  !Array.isArray(value) &&
  Object.keys(value).length === keys.length &&
  keys.every((k) => Object.hasOwn(value, k));

const jsonResponse = (status, body) =>
  new Response(JSON.stringify(body), {
    status,
    headers: {
      'Content-Type': 'application/json; charset=utf-8',
      'Cache-Control': 'no-store',
      'X-Content-Type-Options': 'nosniff',
    },
  });

function getCrewEntries(snapshot) {
  const crewObj = snapshot?.crew;
  if (!crewObj || typeof crewObj !== 'object' || Array.isArray(crewObj)) {
    throw Error('Invalid snapshot crew');
  }
  const crewMap = new Map(Object.entries(crewObj));
  return LOGINS.map((login) => {
    const entry = crewMap.get(login);
    if (!entry || !exact(entry, COUNTS)) {
      throw Error('Invalid snapshot crew entry');
    }
    return [
      login,
      {
        commits: entry.commits,
        opened: entry.opened,
        reviewed: entry.reviewed,
      },
    ];
  });
}

export function isFreshnessEnabled(env) {
  return (
    typeof env?.LEADERBOARD_FRESHNESS_SECRET === 'string' &&
    SECRET_RE.test(env.LEADERBOARD_FRESHNESS_SECRET)
  );
}

export async function canonicalAggregateHash(snapshot) {
  const canonical = {
    as_of: snapshot.as_of,
    crew: Object.fromEntries(getCrewEntries(snapshot)),
    scope: snapshot.scope,
  };
  const bytes = new TextEncoder().encode(JSON.stringify(canonical, null, 2) + '\n');
  const digest = new Uint8Array(await crypto.subtle.digest('SHA-256', bytes));
  return Array.from(digest, (b) => b.toString(16).padStart(2, '0')).join('');
}

export function sumSnapshotEvents(snapshot) {
  return getCrewEntries(snapshot).reduce(
    (sum, [, entry]) => sum + entry.commits + entry.opened + entry.reviewed,
    0,
  );
}

export function validateFreshness(payload, now = Date.now()) {
  if (!exact(payload, FIELDS)) throw Error('Invalid freshness fields');
  if (payload.schema_version !== 1) throw Error('Invalid schema_version');
  if (payload.org !== ORG) throw Error('Invalid org');
  if (payload.scope !== SCOPE) throw Error('Invalid scope');
  if (typeof payload.as_of !== 'string' || !ISO_DATE.test(payload.as_of)) {
    throw Error('Invalid as_of');
  }
  const day = Date.parse(payload.as_of + 'T00:00:00Z');
  if (!Number.isFinite(day) || new Date(day).toISOString().slice(0, 10) !== payload.as_of) {
    throw Error('Invalid as_of calendar date');
  }
  if (typeof payload.collected_at !== 'string') throw Error('Invalid collected_at');
  const collectedMs = Date.parse(payload.collected_at);
  if (!Number.isFinite(collectedMs) || collectedMs > now + MAX_FUTURE_SKEW_MS) {
    throw Error('Invalid collected_at timestamp');
  }
  if (typeof payload.snapshot_hash !== 'string' || !SHA256_HEX.test(payload.snapshot_hash)) {
    throw Error('Invalid snapshot_hash');
  }
  if (
    typeof payload.total_events !== 'number' ||
    !Number.isSafeInteger(payload.total_events) ||
    payload.total_events < 0 ||
    payload.total_events > MAX_TOTAL_EVENTS
  ) {
    throw Error('Invalid total_events');
  }
  if (
    typeof payload.freshness_ttl_seconds !== 'number' ||
    !Number.isSafeInteger(payload.freshness_ttl_seconds) ||
    payload.freshness_ttl_seconds < MIN_TTL_SECONDS ||
    payload.freshness_ttl_seconds > MAX_TTL_SECONDS
  ) {
    throw Error('Invalid freshness_ttl_seconds');
  }
  const normalizedUtc = new Date(collectedMs).toISOString().replace(/\.\d{3}Z$/, 'Z');
  const stored = {
    schema_version: 1,
    org: payload.org,
    scope: payload.scope,
    collected_at: normalizedUtc,
    as_of: payload.as_of,
    snapshot_hash: payload.snapshot_hash,
    total_events: payload.total_events,
    freshness_ttl_seconds: payload.freshness_ttl_seconds,
  };
  return {
    stored,
    collectedMs,
    normalizedUtc,
    effectiveTtlSeconds: Math.min(payload.freshness_ttl_seconds, MAX_EFFECTIVE_TTL_SECONDS),
  };
}

export async function verifyBearerSecret(request, env) {
  if (!isFreshnessEnabled(env)) return false;
  const header = request.headers.get('authorization') || '';
  if (!header.startsWith('Bearer ')) return false;
  const supplied = header.slice(7);
  if (!supplied || supplied.length > 512) return false;
  const enc = new TextEncoder();
  const [expectedHash, suppliedHash] = await Promise.all([
    crypto.subtle.digest('SHA-256', enc.encode(env.LEADERBOARD_FRESHNESS_SECRET)),
    crypto.subtle.digest('SHA-256', enc.encode(supplied)),
  ]);
  const a = new Uint8Array(expectedHash);
  const b = new Uint8Array(suppliedHash);
  let diff = 0;
  for (let i = 0; i < a.length; i++) {
    diff |= (a.at(i) ?? 0) ^ (b.at(i) ?? 0);
  }
  return diff === 0;
}

async function readBoundedJson(request) {
  const len = request.headers.get('content-length');
  if (len !== null && (!/^\d+$/.test(len) || Number(len) > MAX_FRESHNESS_BYTES)) {
    throw Error('Body too large');
  }
  const contentType = (request.headers.get('content-type') || '').split(';')[0].trim().toLowerCase();
  if (contentType !== 'application/json' || !request.body) {
    throw Error('Expected application/json body');
  }
  const reader = request.body.getReader();
  const chunks = [];
  let size = 0;
  try {
    while (true) {
      const { done, value } = await reader.read();
      if (done) break;
      size += value.byteLength;
      if (size > MAX_FRESHNESS_BYTES) {
        await reader.cancel();
        throw Error('Body too large');
      }
      chunks.push(value);
    }
  } finally {
    reader.releaseLock();
  }
  const bytes = new Uint8Array(size);
  let offset = 0;
  for (const chunk of chunks) {
    bytes.set(chunk, offset);
    offset += chunk.byteLength;
  }
  const text = new TextDecoder('utf-8', { fatal: true, ignoreBOM: false }).decode(bytes);
  return JSON.parse(text);
}

export async function handleFreshnessHeartbeat(request, env, now = Date.now()) {
  const url = new URL(request.url);
  if (url.pathname !== FRESHNESS_PATH || url.search) {
    return jsonResponse(404, { error: 'not_found' });
  }
  if (request.method !== 'POST') {
    return jsonResponse(405, { error: 'method_not_allowed' });
  }
  if (!(await verifyBearerSecret(request, env))) {
    return jsonResponse(401, { error: 'unauthorized' });
  }
  let parsed;
  try {
    const rawBody = await readBoundedJson(request);
    parsed = validateFreshness(rawBody, now);
    if (now - parsed.collectedMs > parsed.effectiveTtlSeconds * 1000) {
      throw Error('Stale heartbeat rejected');
    }
  } catch {
    return jsonResponse(400, { error: 'invalid_freshness' });
  }

  let snapshot;
  try {
    const rawSnapshot = await env.LEADERBOARD_KV.get(SNAPSHOT_KV_KEY);
    if (typeof rawSnapshot !== 'string' || rawSnapshot.length > 16384) {
      return jsonResponse(409, { error: 'snapshot_unavailable' });
    }
    snapshot = JSON.parse(rawSnapshot);
    const expectedHash = await canonicalAggregateHash(snapshot);
    const expectedTotal = sumSnapshotEvents(snapshot);
    if (
      parsed.stored.scope !== snapshot.scope ||
      parsed.stored.snapshot_hash !== expectedHash ||
      parsed.stored.total_events !== expectedTotal
    ) {
      return jsonResponse(409, { error: 'snapshot_mismatch' });
    }
  } catch {
    return jsonResponse(409, { error: 'snapshot_unavailable' });
  }

  try {
    await env.LEADERBOARD_KV.put(FRESHNESS_KV_KEY, JSON.stringify(parsed.stored), {
      expirationTtl: parsed.effectiveTtlSeconds,
    });
    return jsonResponse(200, {
      ok: true,
      collected_at: parsed.normalizedUtc,
      snapshot_hash: parsed.stored.snapshot_hash,
    });
  } catch {
    return jsonResponse(503, { error: 'storage_unavailable' });
  }
}

export async function resolveSnapshotFreshness({ snapshot, data, freshnessRaw, now = Date.now() }) {
  if (typeof freshnessRaw !== 'string' || freshnessRaw.length === 0 || freshnessRaw.length > MAX_FRESHNESS_BYTES) {
    return data;
  }
  try {
    const parsed = validateFreshness(JSON.parse(freshnessRaw), now);
    if (parsed.stored.scope !== data.scope) return data;
    if (now - parsed.collectedMs > parsed.effectiveTtlSeconds * 1000) return data;
    if (data.observedAt) {
      const snapshotObservedMs = Date.parse(data.observedAt);
      if (Number.isFinite(snapshotObservedMs) && parsed.collectedMs < snapshotObservedMs) {
        return data;
      }
    }
    const [expectedHash, expectedTotal] = await Promise.all([
      canonicalAggregateHash(snapshot),
      Promise.resolve(sumSnapshotEvents(snapshot)),
    ]);
    if (
      parsed.stored.snapshot_hash !== expectedHash ||
      parsed.stored.total_events !== expectedTotal
    ) {
      return data;
    }
    return {
      ...data,
      observedAt: parsed.normalizedUtc,
      stale: false,
    };
  } catch {
    return data;
  }
}
