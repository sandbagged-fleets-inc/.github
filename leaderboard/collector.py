"""Trusted host, one-shot aggregate adapter. No credentials or external transport.

Call with an independently owner-authorized instance of the reviewed existing
update_org_profile module. Do not invoke that module's main() or render().
Only a supplied, separately authorized publisher may write an aggregate.
"""
from datetime import datetime, timezone
from typing import Callable
import json

ORG = "sandbagged-fleets-inc"
LOGINS = frozenset(("kyroxova", "adrian-linden", "julian-valedev", "ellis-briar",
                   "mira-wren", "theo-marlowe", "avery-stone"))
COUNTS = ("commits", "opened", "reviewed")
KEY = "approved-crew-snapshot"
SCOPE = "public_and_private_organization_repositories"
MAX_COUNT = 100_000_000
RETRY_SECONDS = 3600

def _valid_count(value):
    return type(value) is int and 0 <= value <= MAX_COUNT

def collect_once(source, *, owner_authorized=False, expected_repo_ids=(),
                 publisher: Callable | None = None, publish_authorized=False,
                 clock=lambda: datetime.now(timezone.utc)):
    """Collect one fresh private-inclusive snapshot or a sanitized failure.

    expected_repo_ids is the independent owner-approved complete inventory
    matching the existing script's eligibility policy (including fork entries
    in inventory even if contribution counting skips them). Keep it local.
    The caller must establish and verify its own GitHub authorization context.
    This function never introspects credentials or configures authentication.

    publisher(key, serialized_aggregate) is an injected authorized interface.
    It must signal positive durable acknowledgement with literal True. No
    direct Cloudflare API, account selection, or secret access is implemented.
    """
    if owner_authorized is not True or (publisher is not None and publish_authorized is not True):
        return {"status": "authorization_required"}
    if getattr(source, "ORG", None) != ORG:
        return {"status": "source_scope_unverified"}
    if not expected_repo_ids or any(type(x) is not int or x <= 0 for x in expected_repo_ids):
        return {"status": "inventory_unverified"}
    expected = frozenset(expected_repo_ids)
    try:
        repos = source.all_org_repos()
        if not isinstance(repos, list):
            return {"status": "inventory_unverified"}
        ids = [repo.get("id") for repo in repos]
        if (any(type(i) is not int or i <= 0 for i in ids) or
            len(ids) != len(set(ids)) or frozenset(ids) != expected or
            any(repo.get("owner", {}).get("login", "").lower() != ORG for repo in repos) or
            not any(repo.get("private") is True for repo in repos)):
            return {"status": "inventory_unverified"}
        stats = source.contributions(repos, private=True, allowed=LOGINS)
        if not isinstance(stats, dict) or not set(stats).issubset(LOGINS):
            return {"status": "aggregate_unverified"}
        crew = {}
        for login in sorted(LOGINS):
            row = stats.get(login, {})
            if not isinstance(row, dict) or (login in stats and any(key not in row for key in COUNTS)):
                return {"status": "aggregate_unverified"}
            selected = {key: row.get(key, 0) for key in COUNTS}
            if not all(_valid_count(value) for value in selected.values()):
                return {"status": "aggregate_unverified"}
            crew[login] = selected
        observed = clock()
        if not isinstance(observed, datetime) or observed.utcoffset() is None:
            return {"status": "clock_unverified"}
        observed = observed.astimezone(timezone.utc)
        snapshot = {"version": 2, "scope": SCOPE, "as_of": observed.date().isoformat(),
                    "observed_at": observed.isoformat(timespec="seconds").replace("+00:00", "Z"),
                    "crew": crew}
    except Exception:
        # API limits, transient failures and incomplete API responses must
        # not overwrite the last confirmed snapshot or expose raw errors.
        return {"status": "collection_failed", "retry_after_seconds": RETRY_SECONDS}
    if publisher is None:
        return {"status": "collected_dry_run", "snapshot": snapshot}
    try:
        if publisher(KEY, json.dumps(snapshot, separators=(",", ":"), sort_keys=True)) is not True:
            return {"status": "publication_unconfirmed"}
    except Exception:
        return {"status": "publication_unconfirmed"}
    return {"status": "published", "snapshot": snapshot}
