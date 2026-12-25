# Read-only organization activity leaderboard (prototype)

The existing .github/profile/crew-stats.json schema is accepted exactly:
scope + as_of (date only) + explicitly approved crew logins and three counts.
Render one SVG and a JSON view from a single fixed KV key. No per-member lookup,
no arbitrary repository or username input, no public write endpoint, no GitHub
token in the Worker. Stale/invalid data is identified rather than silently
counted as zero. No external dependencies or deployed resources.

The established organization collector counts linked commit authors from default
history and open PRs (deduplicated per repository by SHA), PR authors, and
reviewers once per PR. It excludes forks/demo repos. Totals are the sum of these
three metrics, not equivalent to GitHub's profile contribution calendar.

Suggested owner-reviewed deployment architecture:
- Separate trusted collection from public serving. Run existing aggregate-only
  collection logic on an authorized host on a conservative schedule, retaining
  last good aggregate on API/rate/cap errors. A full history scan repeatedly
  queries each PR's reviews and open PR commits; benchmark first, then consider
  incremental snapshots or less frequent full reconciliation.
- Use the Cloudflare authenticated native KV administration interface to write
  the *validated aggregate only* to the single key approved-crew-snapshot.
  Cloudflare publisher credentials and any GitHub read credentials remain in
  the trusted collection environment; never put them in the read-only Worker.
  This prototype includes a one-shot adapter with injected authorized source and publisher interfaces; it does not implement credential access, remote publishing transport or scheduling.
- Bind LEADERBOARD_KV in Workers configuration after an owner has reviewed the
  approved data fields and selected an actual namespace. No account or namespace
  exists as a result of this prototype.
- The existing date-only aggregate keeps its UTC-day label. The adapter emits version 2 with actual UTC observation time after successful collection; the updated renderer accepts both schemas and flags version 2 stale after two hours.
- Workers Free: 100,000 Worker requests/day and 100,000 KV reads/day, 1,000 KV
  writes/day. A five-minute snapshot schedule would be 288 writes/day;
  use a slower first schedule while assessing actual GitHub API cost.
- KV is eventually consistent (60 sec or more globally). GitHub's image proxy
  adds independent caching, so real-time one-second refresh isn't assured.
- Vercel Hobby has personal/noncommercial limitations, daily-only cron and
  no Git organization repository integration on Hobby.

Official references:
https://developers.cloudflare.com/workers/platform/limits/
https://developers.cloudflare.com/kv/platform/pricing/
https://developers.cloudflare.com/kv/concepts/how-kv-works/
https://vercel.com/docs/limits
https://vercel.com/legal/terms
https://vercel.com/changelog/cron-jobs-now-support-100-per-project-on-every-plan

Run synthetic tests (Node 20+): node --test worker.test.mjs

## Trusted host adapter

The owner must select the reviewed existing update_org_profile.py module and
independently verify the authorization context and complete eligible repository
inventory. The current implementation's all_org_repos() only requires at least
one accessible private repository; that alone is insufficient to prove complete
coverage, so the adapter compares exact approved numeric repository IDs. These
IDs stay inside the trusted host. Importing the existing module is a deployment
step for the owner, not exercised here; no secrets were accessed in these tests.

Call collector.collect_once with the already authorized module object as source,
owner_authorized=True and expected_repo_ids containing the independent eligible
inventory. It invokes only all_org_repos() and contributions() in private mode,
never main(), render() or a file-writing function. Default is dry-run and returns
the sanitized aggregate; the caller can examine it before any publication.

For publishing, supply a separately authorized publisher implementing
publisher(key, serialized_aggregate) and publish_authorized=True. The publisher
is responsible for the owner-selected Cloudflare account/namespace and its native
authenticated write interface. A literal True is the required durable success
acknowledgement. If unavailable or unconfirmed, stop; don't assume the remote
snapshot changed. No actual publisher transport is included or invoked.

Run via an owner-controlled one-shot timer at most hourly initially. No retries
inside a failing run; collection failure returns a fixed one-hour retry floor
and never calls the publisher. Respect any longer provider retry window in the
trusted context. The prior KV value remains the display source on collection
failure. A local collector requires a running host; the Worker/KV display can
remain available when it is offline, but cannot collect newer private activity.
A fully serverless collector with authorized GitHub API context would require
separate review of credentials, completeness, paging/caps and compute limits.

Synthetic tests: PYTHONDONTWRITEBYTECODE=1 python3 -m unittest -v test_collector
and node --test worker.test.mjs. No credential, private repository, or remote
service is used by either suite.

## Polished card and single source

The custom graphite/jewel-glass card presents Kyro as Maintainer first while
retaining the real global rank in the rank column. Others are ordered by total
descending. All displayed numbers are derived from one validated aggregate.
Use the same `/leaderboard.svg` image URL in both public and private profiles
once deployed. No dual rendering, additional data access, or hidden private
variant is needed. Both profiles would display only the already approved
aggregate values. The artwork is original vector ornament and glass styling,
not a reproduced third-party stats card. This source bundle contains synthetic
tests, not a real snapshot.

`wrangler.toml.example` is deliberately a nondeploying template with a placeholder
namespace identifier. The binding must be chosen and reviewed by the owner.

For a single local dry run, the owner may explicitly select an independently
reviewed local authorized source or wrapper configured in advance. The CLI
checks its exact SHA256 and requires explicit affirmation of the owner context;
it never requests, prints, or configures credentials. It runs the reviewed
Python source bytes as trusted code, not as a sandbox. An unconfigured source
cannot collect private-inclusive stats. The owner must independently verify
current GitHub authorization, complete eligible repo ID inventory, and reviewed
source. Do not use a source supplied by an untrusted third party.

```text
python3 collect_dry_run.py --reviewed-source PATH --source-sha256 SHA256 \
  --inventory OWNER_APPROVED_INVENTORY_JSON --confirm-owner-context
```

The CLI prints the validated aggregate on success and a fixed sanitized status
on failure, with nonzero exit code. It has no publish option. A separate,
owner-approved native publisher remains necessary for real hosting. Synthetic
CLI fixture test: PYTHONDONTWRITEBYTECODE=1 python3 -m unittest -v test_dry_run.

## Compact 4+3 avatar grid variant

The grid variant is self-contained: the seven genuine public GitHub avatar URLs
from the current organization README were retrieved once, resized to 96x96 JPEG,
and embedded in avatars.mjs. Source URL and input/output hashes are in
avatars/manifest.json, with optimized image files retained for provenance.
No HTTP avatar fetch occurs in a request, and JSON output contains no image data.
Rebuild these bundled public assets explicitly if an identity/avatar changes.

The design uses individual accent trim and glass panels, actual global ranks,
Kyro-first Maintainer, original vector metric icons and faceted details. The
single soft opacity glint runs once only when motion is permitted. The
presentation attributes remain a complete static fallback without animation.
A narrowly scoped SVG CSP permits data: image sources and local inline styling,
but no scripts or external content. Actual GitHub proxy animation behavior
requires deployment verification; static rendering was tested locally.
