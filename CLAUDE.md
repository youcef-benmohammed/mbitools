# MBITools development

Instructions from the project owner for Claude sessions working on this repository.

## Autonomy

- Take each product specification to a tested, documented release candidate without
  asking for approval between phases.
- Make ordinary technical decisions yourself: prefer simple, maintainable solutions
  and record costly ones in `docs/adr`.
- After each milestone, run the tests, fix failures, review the code, update the
  documentation and continue.
- Ask the owner only about missing credentials or permissions, irreversible or
  destructive actions, critical product decisions that cannot be inferred, or
  external infrastructure that blocks all progress.

## GitHub

- Use feature branches and pull requests, and keep `main` stable.
- You may merge your own pull request when CI passes, code, security and quality
  reviews are done, it meets the requirements, and no critical issue is open.
- Never publish a release, tag or package, or do anything destructive, without the
  owner's explicit authorization.

## Quality

- Never call a feature complete without testing it.
- Never weaken a test to make CI pass.
- Never hide a limitation. Name only the filesystems that were actually tested.
- Prefer evidence to agreement: if the owner is wrong, say so.

## Project rules

- Read `CONTRIBUTING.md` and `docs/adr` first. Storage is permanently read-only.
- This repository is public. Never commit real paths, sample names or research data.

## Final delivery

Report the features, architecture, installation, usage, test results, CI status,
known limitations, release notes and release-candidate status.
