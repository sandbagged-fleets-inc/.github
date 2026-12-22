# Sandbagged Fleets organization infrastructure

This public community repository hosts the [organization profile](profile/README.md), shared contribution and security guidance, issue/PR templates, reusable CI and organization workflow starter templates.

The profile updater reads **public organization repositories only**, paginates GitHub API results, and replaces the marked blocks in `profile/README.md`. A daily GitHub Actions workflow and manual dispatch refresh its contributors, crew cards, milestones and releases. The public sections use the repository-scoped GitHub token. A separate optional read-only organization token in the repository Actions secret `ORG_STATS_TOKEN` refreshes **only per-crew aggregate organization counts**, including private work. The generated snapshot contains commits, PRs opened, and distinct PRs reviewed; it never contains private repository names, PR identifiers/titles, contents, or private-only non-crew contributor identities. Without the secret the last approved private snapshot remains visible and dated; public data still refreshes. Scope the token to this organization with Contents and Pull requests read-only (Metadata implicit), including future repositories. Do not use an owner full-access token.

To verify locally:

```sh
python3 -m unittest discover -s tests -v
python3 scripts/update_org_profile.py
```

An authorized maintainer can refresh the private aggregate locally using `python3 scripts/update_org_profile.py --owner-cli` with the already authenticated GitHub CLI. No credential is printed or stored by the script.

The maintainer can update `profile/crew.json` when team identities change; the generated sections need no manual editing. Shared CI checks JSON and optionally root npm projects; use appropriate language-specific checks for other stacks.
