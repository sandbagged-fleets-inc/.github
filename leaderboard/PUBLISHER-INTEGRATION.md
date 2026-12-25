# Scoped publisher integration – source only

This adapter is dedicated to the already reviewed public aggregate leaderboard.
No GitHub credentials or repository IDs are sent to Cloudflare. The only
Worker secret is a unique, independently owner-generated upload HMAC key (at
least 32 random bytes, base64url encoded); never reuse a GitHub/Cloudflare token.
This bundle deliberately contains no real key, endpoint, deployed resource or
credentials.

## Worker integration

Copy `upload.mjs` beside the renderer and add these lines to the renderer's
existing fetch dispatcher, before its GET-only method gate:

```js
import { handleAggregateUpload, UPLOAD_PATH } from './upload.mjs';
// Inside fetch(request, env), before the GET-only gate:
if (new URL(request.url).pathname === UPLOAD_PATH) {
  return handleAggregateUpload(request, env);
}
```

Existing `LEADERBOARD_KV` binding and GET `/leaderboard.svg`/`.json` routes
remain unchanged. No other endpoint or namespace is introduced. Bind the
unique secret as `LEADERBOARD_UPLOAD_SECRET` through the owner's Worker secret
store, never source or public environment variables. Both the trusted server
and Worker must hold the same HMAC key; Worker receives nothing but a signed
aggregate. Host publisher refuses redirects and proxy routing, requires the
owner-pinned HTTPS DNS hostname and exact `/api/aggregate` path, and sends only
the validated seven-member aggregate. The signature authenticates Unix-second
timestamp + newline + transmitted JSON bytes; requests expire after two minutes.
Input body is bounded to 8 KiB and exact version-2 schema. Older or conflicting
snapshots are rejected; same timestamp+same canonical aggregate is idempotent.
Malformed existing snapshots fail closed; no delete/empty-overwrite fallback.

KV reads are eventually consistent, so this implementation is **not** a global
atomic CAS. It relies on exactly one authorized publisher, stable local flock,
minimum one-hour attempt interval and a much shorter HMAC replay window. Do not
run a second producer or other KV administrator writes while the timer is active.
A KV provider failure is unconfirmed, never a positive ack; the host does not
retry within the same run. The existing renderer reads the last committed value.
A transactional Durable Object could strengthen concurrent-writer semantics in a
future separately reviewed migration; no such resource is required or created.

## Owner-side one-shot and timer example (not installed)

Verify the exact existing reviewed Python profile script is read-only when
`USE_GH_CLI=True`; select and record its SHA256. Independently approve complete
eligible numeric repo inventory (JSON array, local only). The host verifies the
configured existing absolute `gh` executable returns exactly `adrian-linden`
with `gh api user` before importing the pinned source; token environment
overrides are removed and CLI mode is enabled. No token files or new setup.
Create a private 0700 owner-only directory; place approved inventory JSON and
owner-generated HMAC secret in separate 0600 regular files there. The lock file
is created owner-only in that directory and must be stable across all runs.

Example command; substitute all literal paths and the **actual approved**
dedicated Worker hostname. Do not install or run until authorized:

```text
<absolute-python> <reviewed-bundle>/collect_publish.py \
  --reviewed-source <approved-source> --source-sha256 <approved-sha256> \
  --inventory <private-dir>/inventory.json --gh-cli <owner-home>/.local/bin/gh \
  --endpoint https://<approved-worker-host>/api/aggregate \
  --secret-file <private-dir>/upload-secret --lock-file <private-dir>/collector.lock \
  --confirm-owner-context --confirm-approved-public-aggregate
```

Illustrative user service (`ExecStart` is the exact single line above, with
absolute substituted paths; no secret literal):

```ini
[Unit]
Description=Collect scoped public crew aggregate
[Service]
Type=oneshot
ExecStart=<exact command above>
TimeoutStartSec=20min
NoNewPrivileges=yes
PrivateTmp=yes
ProtectSystem=strict
ProtectHome=read-only
ReadWritePaths=<private-dir>
```

Illustrative timer (no overlapping catch-up bursts; local lock and persisted
hourly attempt floor also apply to manual invocations):

```ini
[Unit]
Description=Refresh crew aggregate conservatively
[Timer]
OnBootSec=10min
OnUnitInactiveSec=1h
RandomizedDelaySec=2min
Unit=crew-aggregate.service
[Install]
WantedBy=timers.target
```

Validate the user-systemd hardening directives and the existing authenticated
CLI context on the intended host before enabling. Do not weaken access boundaries
or copy CLI authentication to Workers. Full scan may hit API rate limits; the
adapter never retries a failed run, returns a sanitized status, and waits at
least one hour since previous attempted start. Retain existing last snapshot
on collection errors. Public JSON/SVG can also be delayed by GitHub image proxy
and KV caching; timestamp is actual observation, not claimed real-time.

## Synthetic tests

`node --test upload.test.mjs` and
`PYTHONDONTWRITEBYTECODE=1 python3 -m unittest -v test_publisher`.
Tests use fake KV, mock CLI, fake HTTP, and disposable files only. No upload,
Cloudflare deployment, remote call, real secret, or systemd install performed.
