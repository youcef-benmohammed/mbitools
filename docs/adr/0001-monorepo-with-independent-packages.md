# 0001: Monorepo with independent packages

## Status

Accepted, 2026-12-24.

## Context

MBITools may grow to several applications. Users should install only what they
need, while maintainers should not duplicate CI, documentation and tooling.

## Decision

- Keep all applications in one repository, one package each under `packages/`.
- Version and release each package separately, with tags such as `storage-v0.1.0`.
- Applications never import each other. They exchange versioned, documented files.
- Create a shared package only when two released applications need the same stable
  behaviour.

## Consequences

- Some code may be duplicated for a while.
- The uv workspace shares one lockfile and one Python version range. An
  application with conflicting dependencies must leave the workspace.
