# Repository security settings

These settings are stored in GitHub, not in Git, so only an administrator of the
repository can apply them. Last checked on 2026-12-24.

| Setting | Found | Wanted |
|---|---|---|
| Private vulnerability reporting | Off | **On** |
| Protection of `main` | None | **Ruleset in this repository** |
| Dependabot alerts | Not checked | **On** |
| Dependabot security updates | Off | **On** |
| Secret scanning and push protection | On | On |
| Actions restricted to full commit SHAs | Not checked | Recommended |

## Apply them

Each command needs the [GitHub CLI](https://cli.github.com/) and an administrator
account. Every setting is also on the repository's **Settings** page.

Private vulnerability reporting, which [SECURITY.md](../SECURITY.md) relies on:

```bash
gh api -X PUT repos/youcef-benmohammed/mbitools/private-vulnerability-reporting
```

Dependabot alerts, then security updates:

```bash
gh api -X PUT repos/youcef-benmohammed/mbitools/vulnerability-alerts
```

```bash
gh api -X PUT repos/youcef-benmohammed/mbitools/automated-security-fixes
```

Protection of `main`. Run this once, from the root of the repository:

```bash
gh api -X POST repos/youcef-benmohammed/mbitools/rulesets --input .github/rulesets/main.json
```

## What the ruleset does

- `main` cannot be deleted or force-pushed, and changes need a pull request.
- These checks must pass on an up-to-date branch: `lint`, `package`,
  `test (3.11)` to `test (3.14)`, `dependencies` and `code-analysis`.
- Review comments must be resolved.
- No approval is required, because GitHub does not let authors approve their own pull
  requests and the project has one maintainer. Require one when there are two.
- Nobody can bypass it, including administrators. They can edit the ruleset.

Change `.github/rulesets/main.json` whenever a job is renamed or a Python version is
added. Otherwise pull requests wait for a check that never runs.

## Automatic checks

| Check | When | What |
|---|---|---|
| `dependencies` | Pull requests, `main`, weekly | Known vulnerabilities in locked packages, with pip-audit |
| `code-analysis` | Pull requests, `main`, weekly | Security analysis of the Python code and workflows, with CodeQL |
| Dependabot | Weekly | Update pull requests, at least 7 days after a release |

Before a first release on PyPI, use trusted publishing instead of a stored token, with
a GitHub environment that requires your approval.
