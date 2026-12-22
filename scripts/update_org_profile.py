#!/usr/bin/env python3
"""Render public-only Sandbagged Fleets organization profile sections."""
from __future__ import annotations

import html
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
API = "https://api.github.com"
TOKEN = os.environ.get("GITHUB_TOKEN", "")
INFRA = {".github", "project-template"}
LOGIN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9-]{0,38}$")

def esc(text):
    return html.escape(str(text), quote=True)

def markdown(text):
    return esc(text).replace("|", "&#124;").replace("\n", " ").replace("[", "&#91;").replace("]", "&#93;").replace("`", "&#96;")

def url_path(value):
    return urllib.parse.quote(str(value), safe="")

def get(path, *, absent=False):
    if not path.startswith("/") or path.startswith("//"):
        raise ValueError("Unexpected API path")
    headers = {"Accept": "application/vnd.github+json", "User-Agent": "sandbagged-fleets-profile", "X-GitHub-Api-Version": "2022-11-28"}
    if TOKEN:
        headers["Authorization"] = "Bearer " + TOKEN
    try:
        with urllib.request.urlopen(urllib.request.Request(API + path, headers=headers), timeout=30) as response:
            if response.status == 204:
                return None
            return json.load(response)
    except urllib.error.HTTPError as error:
        if absent and error.code == 404:
            return None
        raise

def pages(path):
    page = 1
    sep = "&" if "?" in path else "?"
    while True:
        result = get(f"{path}{sep}per_page=100&page={page}") or []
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
         and not r.get("archived") and not r.get("disabled")),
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

def contributions(repos):
    stats = {}
    for repo in repos:
        if repo.get("fork"):
            continue
        for c in pages(repo_api(repo) + "/contributors?anon=false"):
            login = c.get("login", "")
            if not LOGIN.fullmatch(login) or c.get("type") != "User":
                continue
            item = stats.setdefault(login.lower(), {"login": login, "count": 0, "repos": set()})
            item["count"] += int(c.get("contributions", 0))
            item["repos"].add(repo["name"])
    return stats

def card(login, name, subtitles):
    if not LOGIN.fullmatch(login):
        raise ValueError("Invalid GitHub login")
    profile = f"https://github.com/{url_path(login)}"
    # GitHub-hosted avatar endpoint always follows current profile picture.
    avatar = f"{profile}.png?size=128"
    lines = "<br />".join(f"<sub>{esc(s)}</sub>" for s in subtitles)
    return f'<td align="center" width="180"><a href="{profile}"><img src="{avatar}" width="72" alt="{esc(name)}" /><br /><b>{esc(name)}</b></a><br />{lines}</td>'

def table(cells, width=3):
    return "<table>\n" + "\n".join("  <tr>\n    " + "\n    ".join(cells[i:i+width]) + "\n  </tr>" for i in range(0, len(cells), width)) + "\n</table>"

def render_crew(roster, stats):
    seen = set()
    cells = []
    for member in roster:
        login = member["login"]
        if login.lower() in seen:
            raise ValueError("Duplicate crew identity")
        seen.add(login.lower())
        n = stats.get(login.lower(), {}).get("count", 0)
        cells.append(card(login, member["name"], [member["role"], member["unit"], f"{n} public org commits"]))
    return table(cells)

def render_contributors(stats):
    ordered = sorted(stats.values(), key=lambda c: (-c["count"], c["login"].lower()))
    if not ordered:
        return "_No public organization contributions yet._"
    cells = [card(c["login"], c["login"], [f'{c["count"]} commits', ", ".join(sorted(c["repos"]))]) for c in ordered]
    return table(cells, width=4)

def replace_block(text, name, replacement):
    start, end = f"<!-- {name}:START -->", f"<!-- {name}:END -->"
    if text.count(start) != 1 or text.count(end) != 1 or text.index(start) >= text.index(end):
        raise ValueError(f"Expected exactly one ordered marker pair for {name}")
    return text[:text.index(start)+len(start)] + "\n" + replacement + "\n" + text[text.index(end):]

def render(original, repos, roster):
    projects, milestones = project_sections(repos)
    stats = contributions(repos)
    text = original
    for name, value in (("CREW", render_crew(roster, stats)), ("PROJECTS", projects), ("MILESTONES", milestones), ("CONTRIBUTORS", render_contributors(stats))):
        text = replace_block(text, name, value)
    return text

def main():
    original = README.read_text(encoding="utf-8")
    roster = json.loads(CREW.read_text(encoding="utf-8"))
    updated = render(original, public_repos(), roster)
    if updated != original:
        README.write_text(updated, encoding="utf-8")
        print("Updated public organization profile")
    else:
        print("Profile already up to date")

if __name__ == "__main__":
    main()
