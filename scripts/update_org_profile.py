#!/usr/bin/env python3
"""Render public-only Sandbagged Fleets organization profile sections."""
from __future__ import annotations

import html
import argparse
import subprocess
from datetime import date
import json
import os
import re
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

ORG = "sandbagged-fleets-inc"
ROOT = Path(__file__).resolve().parent.parent
README = ROOT / "profile/README.md"
CREW = ROOT / "profile/crew.json"
AGGREGATE = ROOT / "profile/crew-stats.json"
API = "https://api.github.com"
TOKEN = os.environ.get("GITHUB_TOKEN", "")
PRIVATE_TOKEN = os.environ.get("ORG_STATS_TOKEN", "")
USE_GH_CLI = False
DEMO_REPOS = {"demo-repository", "crispy-happiness-demo-repository"}
INFRA = {".github", "project-template"}
LOGIN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9-]{0,38}$")

def esc(text):
    return html.escape(str(text), quote=True)

def markdown(text):
    return esc(text).replace("|", "&#124;").replace("\n", " ").replace("[", "&#91;").replace("]", "&#93;").replace("`", "&#96;")

def url_path(value):
    return urllib.parse.quote(str(value), safe="")

def get(path, *, absent=False, private=False):
    if not path.startswith("/") or path.startswith("//"):
        raise ValueError("Unexpected API path")
    if USE_GH_CLI and private:
        result = subprocess.run(["gh", "api", "--method", "GET", path], text=True, capture_output=True)
        if result.returncode:
            if absent and "404" in result.stderr:
                return None
            raise RuntimeError("Private organization API request failed; snapshot not updated")
        return json.loads(result.stdout) if result.stdout.strip() else None
    headers = {"Accept": "application/vnd.github+json", "User-Agent": "sandbagged-fleets-profile", "X-GitHub-Api-Version": "2022-11-28"}
    token = PRIVATE_TOKEN if private else TOKEN
    if private and not token:
        raise RuntimeError("Private stats credential is not configured")
    if token:
        headers["Authorization"] = "Bearer " + token
    try:
        with urllib.request.urlopen(urllib.request.Request(API + path, headers=headers), timeout=30) as response:
            if response.status == 204:
                return None
            return json.load(response)
    except urllib.error.HTTPError as error:
        if absent and error.code == 404:
            return None
        if private:
            raise RuntimeError("Private aggregate API request failed; previous snapshot preserved") from None
        raise
    except (urllib.error.URLError, ValueError, TimeoutError):
        if private:
            raise RuntimeError("Private aggregate API response failed; previous snapshot preserved") from None
        raise

def pages(path, *, private=False):
    page = 1
    sep = "&" if "?" in path else "?"
    while True:
        result = get(f"{path}{sep}per_page=100&page={page}", private=private) or []
        if not isinstance(result, list):
            raise ValueError("Expected list API response")
        yield from result
        if len(result) < 100:
            return
        page += 1

def public_repos():
    return sorted(
        (r for r in pages(f"/orgs/{ORG}/repos?type=public")
         if r.get("visibility") == "public" and r.get("private") is False
         and r.get("owner", {}).get("login", "").lower() == ORG
         and not r.get("archived") and not r.get("disabled") and r.get("name") not in DEMO_REPOS),
        key=lambda r: r["name"].casefold()
    )

def repo_link(repo):
    return f"https://github.com/{ORG}/{url_path(repo['name'])}"

def repo_api(repo):
    return f"/repos/{ORG}/{url_path(repo['name'])}"

def project_sections(repos):
    projects, milestones = [], []
    for repo in repos:
        name = repo["name"]
        if name in INFRA or repo.get("is_template") or repo.get("fork"):
            continue
        endpoint = repo_api(repo)
        latest = get(endpoint + "/releases/latest", absent=True)
        tag = markdown(latest["tag_name"]) if latest else "Not released"
        release = f"[{tag}]({repo_link(repo)}/releases)" if latest else tag
        projects.append(f"| [**{markdown(name)}**]({repo_link(repo)}) | {markdown(repo.get('description') or '—')} | {release} |")
        for ms in pages(endpoint + "/milestones?state=open"):
            done, waiting = int(ms["closed_issues"]), int(ms["open_issues"])
            total = done + waiting
            pct = round(100 * done / total) if total else 0
            bar = "█" * (pct // 10) + "░" * (10 - pct // 10)
            milestones.append(f"| [{markdown(name)}]({repo_link(repo)}) | [{markdown(ms['title'])}]({repo_link(repo)}/milestone/{int(ms['number'])}) | `{bar}` {pct}% ({done}/{total}) | {release} |")
    p = "| Repository | Description | Latest release |\n| --- | --- | --- |\n" + "\n".join(projects) if projects else "_No public product repositories yet. New public projects appear here automatically._"
    m = "| Repository | Active milestone | Progress | Latest release |\n| --- | --- | --- | --- |\n" + "\n".join(milestones) if milestones else "_No open milestones in public product repositories._"
    return p, m

def contributions(repos, *, private=False, allowed=None):
    stats = {}
    def entry(login, uid=None):
        if not LOGIN.fullmatch(login) or (allowed is not None and login.lower() not in allowed):
            return None
        return stats.setdefault(login.lower(), {"login": login, "id": uid, "commits": 0, "opened": 0, "reviewed": 0, "repos": set()})
    for repo in repos:
        if repo.get("fork") or repo.get("name") in DEMO_REPOS:
            continue
        endpoint = repo_api(repo)
        for c in pages(endpoint + "/contributors?anon=false", private=private):
            if c.get("type") != "User":
                continue
            item = entry(c.get("login", ""), c.get("id"))
            if item is not None:
                item["commits"] += int(c.get("contributions", 0))
                if not private:
                    item["repos"].add(repo["name"])
        for pr in pages(endpoint + "/pulls?state=all", private=private):
            author = pr.get("user") or {}
            if author.get("type") == "User":
                item = entry(author.get("login", ""), author.get("id"))
                if item is not None:
                    item["opened"] += 1
                    if not private:
                        item["repos"].add(repo["name"])
            reviewers = set()
            for review in pages(endpoint + f"/pulls/{int(pr['number'])}/reviews", private=private):
                author = review.get("user") or {}
                login = author.get("login", "")
                if author.get("type") != "User" or review.get("state") not in {"APPROVED","CHANGES_REQUESTED","COMMENTED","DISMISSED"} or not review.get("submitted_at") or login.lower() in reviewers:
                    continue
                item = entry(login, author.get("id"))
                if item is not None:
                    reviewers.add(login.lower())
                    item["reviewed"] += 1
                    if not private:
                        item["repos"].add(repo["name"])
    return stats

def all_org_repos():
    repos = sorted((r for r in pages(f"/orgs/{ORG}/repos?type=all", private=True)
                    if r.get("owner", {}).get("login", "").lower() == ORG
                    and not r.get("archived") and not r.get("disabled") and r.get("name") not in DEMO_REPOS),
                   key=lambda r:r["name"].casefold())
    if not any(r.get("private") is True for r in repos):
        raise RuntimeError("No private organization repositories accessible; refusing incomplete aggregate")
    return repos

def count_stats(stats):
    return {k: int(stats.get(k,0)) for k in ("commits","opened","reviewed")}

def aggregate(roster, public_stats):
    allowed = {m["login"].lower() for m in roster}
    if USE_GH_CLI or PRIVATE_TOKEN:
        overall = contributions(all_org_repos(), private=True, allowed=allowed)
        # Only the explicitly approved crew's aggregate counts are written; no repo names, PR IDs, dates or private contributor list.
        snapshot = {"scope":"public_and_private_organization_repositories", "as_of":date.today().isoformat(),
                    "crew":{login:count_stats(overall.get(login,{})) for login in sorted(allowed)}}
    elif AGGREGATE.exists():
        snapshot = json.loads(AGGREGATE.read_text(encoding="utf-8"))
        if snapshot.get("scope") != "public_and_private_organization_repositories":
            raise ValueError("Unexpected saved stats scope")
        snapshot = {"scope":snapshot["scope"],"as_of":snapshot["as_of"],
                    "crew":{login:count_stats(snapshot.get("crew",{}).get(login,public_stats.get(login,{}))) for login in sorted(allowed)}}
    else:
        snapshot = {"scope":"public_only","as_of":date.today().isoformat(),"crew":{login:count_stats(public_stats.get(login,{})) for login in sorted(allowed)}}
    return snapshot

def avatar_id(login, stats):
    uid = stats.get(login.lower(),{}).get("id")
    if not uid:
        profile = get(f"/users/{url_path(login)}")
        uid = profile["id"]
    return int(uid)

def card(login, name, subtitles, uid):
    if not LOGIN.fullmatch(login):
        raise ValueError("Invalid GitHub login")
    profile = f"https://github.com/{url_path(login)}"
    # Direct GitHub CDN link, consistent with Frosty Studios.
    avatar = f"https://avatars.githubusercontent.com/u/{int(uid)}?v=4&amp;s=144"
    lines = "<br />".join(f"<sub>{esc(s)}</sub>" for s in subtitles)
    return f'<td align="center" width="180"><a href="{profile}"><img src="{avatar}" width="72" alt="{esc(name)}" /><br /><b>{esc(name)}</b></a><br />{lines}</td>'

def table(cells, width=3):
    return "<table>\n" + "\n".join("  <tr>\n    " + "\n    ".join(cells[i:i+width]) + "\n  </tr>" for i in range(0, len(cells), width)) + "\n</table>"

def render_crew(roster, public_stats, snapshot):
    seen = set()
    cells = []
    for member in roster:
        login = member["login"]
        if login.lower() in seen:
            raise ValueError("Duplicate crew identity")
        seen.add(login.lower())
        s = count_stats(snapshot["crew"].get(login.lower(),{}))
        total = sum(s.values())
        cells.append(card(login, member["name"], [member["role"], member["unit"], f"{total} contributions", f"{s['commits']} commits · {s['opened']} PRs opened", f"{s['reviewed']} PRs reviewed"], avatar_id(login, public_stats)))
    scope = "Public + private organization activity" if snapshot["scope"] == "public_and_private_organization_repositories" else "Public organization activity only"
    return table(cells) + f"\n\n<sub>{scope} · snapshot {esc(snapshot['as_of'])}. Counts are default-branch commits + PRs opened + distinct PRs reviewed, not GitHub profile contribution-graph totals.</sub>"

def render_contributors(stats):
    ordered = sorted(stats.values(), key=lambda c: (-sum(count_stats(c).values()), c["login"].lower()))
    if not ordered:
        return "_No public organization contributions yet._"
    cells = []
    for c in ordered:
        s = count_stats(c)
        cells.append(card(c["login"], c["login"], [f"{sum(s.values())} public contributions",f"{s['commits']} commits · {s['opened']} PRs opened",f"{s['reviewed']} PRs reviewed", ", ".join(sorted(c["repos"]))], avatar_id(c["login"],stats)))
    return table(cells, width=4)

def replace_block(text, name, replacement):
    start, end = f"<!-- {name}:START -->", f"<!-- {name}:END -->"
    if text.count(start) != 1 or text.count(end) != 1 or text.index(start) >= text.index(end):
        raise ValueError(f"Expected exactly one ordered marker pair for {name}")
    return text[:text.index(start)+len(start)] + "\n" + replacement + "\n" + text[text.index(end):]

def render(original, repos, roster):
    projects, milestones = project_sections(repos)
    stats = contributions(repos)
    snapshot = aggregate(roster, stats)
    text = original
    for name, value in (("CREW", render_crew(roster, stats, snapshot)), ("PROJECTS", projects), ("MILESTONES", milestones), ("CONTRIBUTORS", render_contributors(stats))):
        text = replace_block(text, name, value)
    return text, snapshot

def main():
    global USE_GH_CLI
    parser = argparse.ArgumentParser()
    parser.add_argument("--owner-cli", action="store_true", help="Use current gh CLI login for a locally authorized private aggregate")
    USE_GH_CLI = parser.parse_args().owner_cli
    original = README.read_text(encoding="utf-8")
    roster = json.loads(CREW.read_text(encoding="utf-8"))
    updated, snapshot = render(original, public_repos(), roster)
    if snapshot["scope"] == "public_and_private_organization_repositories":
        AGGREGATE.write_text(json.dumps(snapshot, indent=2, sort_keys=True)+"\n", encoding="utf-8")
    if updated != original:
        README.write_text(updated, encoding="utf-8")
        print("Updated public organization profile")
    else:
        print("Profile already up to date")

if __name__ == "__main__":
    main()
