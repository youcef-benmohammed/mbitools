# 0002: Storage is permanently read-only

## Status

Accepted, 2026-12-24.

## Context

Storage will inspect research data that may be impossible to replace. "Read-only
by default" would imply a mode that is not.

## Decision

- Storage never changes the contents, names, permissions, ownership or
  modification times of scanned data. No option will enable this.
- It does not generate deletion scripts.
- It writes only to an output path chosen by the user. By default, it refuses to
  write inside the scanned tree or to overwrite a file.
- Findings show evidence and never claim that data is safe to delete.

## Consequences

- Users must act on findings with other tools.
- Listing directories and reading files can still update access times. This must
  be documented.
- Linting blocks common destructive functions, but not every possible one. The
  scanner will also need tests that compare a tree before and after a scan.
