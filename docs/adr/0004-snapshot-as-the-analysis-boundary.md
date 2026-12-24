# 0004: Snapshot as the analysis boundary

## Status

Accepted, 2026-12-24. Not implemented yet.

## Context

Reading metadata for millions of files is slow and can load shared metadata
servers. Many sites can already export file listings.

## Decision

- Scanning or importing a listing produces a snapshot in a SQLite file.
- Analysis and reports read the snapshot, not the filesystem. Opt-in duplicate
  checking is the exception, because it must read file contents.
- The snapshot schema has its own version number.

## Consequences

- Analyses can be repeated without another scan, but they describe the past.
  Reports must show the scan time.
- Snapshots contain paths, which can be sensitive, so they must be private to the
  user by default.
- SQLite files may be on network filesystems, so use one writer and no WAL mode.
