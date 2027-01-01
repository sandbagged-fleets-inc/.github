#!/usr/bin/env python3
"""Render public-only Sandbagged Fleets organization profile sections."""
from __future__ import annotations

import html
import hashlib
import argparse
import shutil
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
BADGES = ROOT / "profile/stats"
BADGE_BASE = "https://raw.githubusercontent.com/sandbagged-fleets-inc/.github/main/profile/stats"
API = "https://api.github.com"
TOKEN = os.environ.get("GITHUB_TOKEN", "")
PRIVATE_TOKEN = os.environ.get("ORG_STATS_TOKEN", "")
USE_GH_CLI = False
GH_EXECUTABLE = None
DEMO_REPOS = {"demo-repository", "crispy-happiness-demo-repository"}
INFRA = {".github", "project-template"}
LOGIN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9-]{0,38}$")

class RejectRedirects(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        # Never forward an API request or its Authorization header to a redirect.
        return None


HTTP_OPENER = urllib.request.build_opener(RejectRedirects())


def resolve_gh_executable():
    # Deliberate local owner mode trusts the operator's absolute PATH entries,
    # not the checkout, current directory, or a relative executable path.
    candidates = [part for part in os.get_exec_path()
                  if Path(part).is_absolute() and Path(part).resolve() != Path.cwd().resolve()
                  and not Path(part).resolve().is_relative_to(ROOT)]
    found = shutil.which("gh", path=os.pathsep.join(candidates)) if candidates else None
    resolved = Path(found).resolve() if found else None
    if not resolved or not resolved.is_file() or resolved.is_relative_to(ROOT) or resolved.is_relative_to(Path.cwd().resolve()):
        raise RuntimeError("Trusted gh executable not found on the absolute PATH")
    return str(resolved)


def esc(text):
    return html.escape(str(text), quote=True)

def markdown(text):
    return esc(text).replace("|", "&#124;").replace("\n", " ").replace("[", "&#91;").replace("]", "&#93;").replace("`", "&#96;")

def url_path(value):
    return urllib.parse.quote(str(value), safe="")

def get(path, *, absent=False, private=False):
    if (not isinstance(path, str) or not path.startswith("/") or path.startswith("//")
            or "\\" in path or "#" in path or any(ord(ch) < 32 or ord(ch) == 127 for ch in path)):
        raise ValueError("Unexpected API path")
    if USE_GH_CLI and private:
        result = subprocess.run([GH_EXECUTABLE, "api", "--hostname", "github.com", "--method", "GET", "--", path],
                                text=True, capture_output=True, timeout=30, check=False)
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
        with HTTP_OPENER.open(urllib.request.Request(API + path, headers=headers), timeout=30) as response:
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
        # For the approved private-inclusive crew snapshot, use actual linked
        # commit identities, not GitHub's cached default-branch contributor totals.
        # Count each SHA once per repository across default history and open PRs.
        seen_commits = set()
        def add_commit(commit):
            sha = commit.get("sha")
            author = commit.get("author") or {}
            if not sha or sha in seen_commits:
                return
            seen_commits.add(sha)
            if author.get("type") != "User":
                return
            item = entry(author.get("login", ""), author.get("id"))
            if item is not None:
                item["commits"] += 1
        if private:
            for commit in pages(endpoint + "/commits", private=True):
                add_commit(commit)
        else:
            for c in pages(endpoint + "/contributors?anon=false", private=False):
                if c.get("type") != "User":
                    continue
                item = entry(c.get("login", ""), c.get("id"))
                if item is not None:
                    item["commits"] += int(c.get("contributions", 0))
                    item["repos"].add(repo["name"])
        for pr in pages(endpoint + "/pulls?state=all", private=private):
            author = pr.get("user") or {}
            if author.get("type") == "User":
                item = entry(author.get("login", ""), author.get("id"))
                if item is not None:
                    item["opened"] += 1
                    if not private:
                        item["repos"].add(repo["name"])
            if private and pr.get("state") == "open":
                # GitHub's PR-commits endpoint has a 250-commit cap. Do not
                # silently publish a partial count at the cap.
                commits = list(pages(endpoint + f"/pulls/{int(pr['number'])}/commits", private=True))
                if len(commits) >= 250:
                    raise RuntimeError("Open PR commit list reaches API cap; previous snapshot preserved")
                for commit in commits:
                    add_commit(commit)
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

# Self-contained SVG glyphs: no external badges or third-party tracking.
ICONS = {
    "total": '<path d="M2 7h2v5H2zM6 4h2v8H6zM10 1h2v11h-2z" fill="currentColor" stroke="none"/>',
    "commits": '<path d="M0 7h4m6 0h4"/><circle cx="7" cy="7" r="3"/>',
    "opened": '<circle cx="3" cy="3" r="2"/><circle cx="3" cy="11" r="2"/><circle cx="11" cy="11" r="2"/><path d="M3 5v4m8 0V5Q11 3 9 3H7m2-2-2 2 2 2"/>',
    "reviewed": '<rect x="1.5" y="1.5" width="11" height="11" rx="3"/><path d="m4 7 2 2 4-4"/>',
}

def badge_svg(s):
    s = count_stats(s)
    # A centered 2x2 grid. All icon + number groups are optically centered
    # within their cells, and label text uses a centered anchor.
    values = [("total", sum(s.values()), "#d7e3ee", "Total", 0, 0),
              ("commits", s["commits"], "#58a6ff", "Commits", 90, 0),
              ("opened", s["opened"], "#bc8cff", "Opened PRs", 0, 35),
              ("reviewed", s["reviewed"], "#56d364", "Reviews", 90, 35)]
    parts = ['<svg xmlns="http://www.w3.org/2000/svg" width="180" height="70" viewBox="0 0 180 70" role="img">', f'<title>{sum(s.values())} total contributions; {s["commits"]} commits; {s["opened"]} pull requests opened; {s["reviewed"]} pull requests reviewed</title>', '<rect x=".5" y=".5" width="179" height="69" rx="9" fill="#161b22" stroke="#30363d"/>', '<path d="M90 7v56M8 35h164" stroke="#30363d"/>']
    for key, value, color, label, cell_x, cell_y in values:
        n = str(value)
        number_width = max(8, 8*len(n))
        left = cell_x + (90 - (14+5+number_width))/2
        parts.append(f'<g transform="translate({left},{cell_y+4})" color="{color}" stroke="currentColor" stroke-width="1.5" fill="none" stroke-linecap="round" stroke-linejoin="round">{ICONS[key]}</g>')
        parts.append(f'<text x="{left+19+number_width/2}" y="{cell_y+16}" text-anchor="middle" fill="#f0f6fc" font-family="system-ui,Arial,sans-serif" font-size="13" font-weight="600">{value}</text>')
        parts.append(f'<text x="{cell_x+45}" y="{cell_y+29}" text-anchor="middle" fill="#a5b4c4" font-family="system-ui,Arial,sans-serif" font-size="9.5">{label}</text>')
    return "".join(parts) + "</svg>\n"

def badge_name(login, scope):
    if not LOGIN.fullmatch(login) or scope not in {"crew","public"}:
        raise ValueError("Invalid badge identity")
    return f"{scope}-{login.lower()}.svg"

def write_badges(roster, public_stats, snapshot):
    BADGES.mkdir(exist_ok=True)
    desired = {badge_name(m["login"],"crew"):badge_svg(snapshot["crew"].get(m["login"].lower(), {})) for m in roster}
    desired.update({badge_name(c["login"],"public"):badge_svg(c) for c in public_stats.values()})
    for filename, content in desired.items():
        path = BADGES / filename
        if not path.exists() or path.read_text(encoding="utf-8") != content:
            path.write_text(content,encoding="utf-8")
    for path in BADGES.glob("*.svg"):
        if re.fullmatch(r"(crew|public)-[a-z0-9-]+\.svg",path.name) and path.name not in desired:
            path.unlink()

def card(login, name, subtitles, uid, stats, scope):
    if not LOGIN.fullmatch(login):
        raise ValueError("Invalid GitHub login")
    profile = f"https://github.com/{url_path(login)}"
    avatar = f"https://avatars.githubusercontent.com/u/{int(uid)}?v=4&amp;s=144"
    lines = "<br />".join(f"<sub>{esc(s)}</sub>" for s in subtitles if s) or "<sub>&nbsp;</sub>"
    s = count_stats(stats)
    alt = f'{sum(s.values())} total contributions, {s["commits"]} commits, {s["opened"]} PRs opened, {s["reviewed"]} PRs reviewed'
    revision = hashlib.sha256(badge_svg(s).encode("utf-8")).hexdigest()[:12]
    badge = f'<img src="{BADGE_BASE}/{badge_name(login,scope)}?v={revision}" width="180" alt="{esc(alt)}" />'
    return f'<td align="center" width="190"><a href="{profile}"><img src="{avatar}" width="72" alt="{esc(name)}" /><br /><b>{esc(name)}</b></a><br />{lines}<br />{badge}</td>'

def table(cells, width=3):
    return '<div align="center">\n<table align="center">\n' + "\n".join("  <tr>\n    " + "\n    ".join(cells[i:i+width]) + "\n  </tr>" for i in range(0, len(cells), width)) + "\n</table>\n</div>"

def render_crew(roster, public_stats, snapshot):
    seen = set()
    cells = []
    def rank(member):
        login = member["login"].lower()
        total = sum(count_stats(snapshot["crew"].get(login, {})).values())
        return (login != "kyroxova", -total, login)
    for member in sorted(roster, key=rank):
        login = member["login"]
        if login.lower() in seen:
            raise ValueError("Duplicate crew identity")
        seen.add(login.lower())
        s = count_stats(snapshot["crew"].get(login.lower(),{}))
        cells.append(card(login, member["name"], [member["role"], member["unit"]], avatar_id(login, public_stats), s, "crew"))
    width = 4 if len(cells) > 6 else 3
    return "\n".join(table(cells[i:i+width], width=width) for i in range(0, len(cells), width))


def render_live_crew():
    return '<div align="center">\n<img src="https://sandbagged-fleets-activity.kyroxova.workers.dev/leaderboard.svg" width="800" alt="Sandbagged Fleets activity leaderboard" />\n</div>'


def render_contributors(stats):
    ordered = sorted(stats.values(), key=lambda c: (-sum(count_stats(c).values()), c["login"].lower()))
    if not ordered:
        return ""
    cells = []
    for c in ordered:
        s = count_stats(c)
        cells.append(card(c["login"], c["login"], [", ".join(sorted(c["repos"]))], avatar_id(c["login"],stats), s, "public"))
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
    crew_logins = {m["login"].lower() for m in roster}
    other_stats = {k:v for k,v in stats.items() if k not in crew_logins}
    extra = render_contributors(other_stats)
    for name, value in (("CREW", render_live_crew()), ("PROJECTS", "## Projects & releases\n\n"+projects if not projects.startswith("_") else ""), ("MILESTONES", "## Roadmap & milestones\n\n"+milestones if not milestones.startswith("_") else ""), ("CONTRIBUTORS","## Contributors & credits\n\n"+extra if extra else "")):
        text = replace_block(text, name, value)
    return text, snapshot, stats

def main():
    global USE_GH_CLI, GH_EXECUTABLE
    parser = argparse.ArgumentParser()
    parser.add_argument("--owner-cli", action="store_true", help="Use current gh CLI login for a locally authorized private aggregate")
    USE_GH_CLI = parser.parse_args().owner_cli
    GH_EXECUTABLE = resolve_gh_executable() if USE_GH_CLI else None
    original = README.read_text(encoding="utf-8")
    roster = json.loads(CREW.read_text(encoding="utf-8"))
    updated, snapshot, public_stats = render(original, public_repos(), roster)
    write_badges(roster, public_stats, snapshot)
    if snapshot["scope"] == "public_and_private_organization_repositories":
        AGGREGATE.write_text(json.dumps(snapshot, indent=2, sort_keys=True)+"\n", encoding="utf-8")
    if updated != original:
        README.write_text(updated, encoding="utf-8")
        print("Updated public organization profile")
    else:
        print("Profile already up to date")

if __name__ == "__main__":
    main()
