# Sandbagged Fleets organization infrastructure

This public community repository hosts the [organization profile](profile/README.md), shared contribution and security guidance, issue/PR templates, reusable CI and organization workflow starter templates.

The profile updater reads **public organization repositories only**, paginates GitHub API results, and replaces the marked blocks in `profile/README.md`. A daily GitHub Actions workflow and manual dispatch refresh its contributors, crew cards, milestones and releases. Private repository content, events and contribution counts are never queried or published. The workflow uses only the repository-scoped GitHub token.

To verify locally:

```sh
python3 -m unittest discover -s tests -v
python3 scripts/update_org_profile.py
```

The maintainer can update `profile/crew.json` when team identities change; the generated sections need no manual editing. Shared CI checks JSON and optionally root npm projects; use appropriate language-specific checks for other stacks.
