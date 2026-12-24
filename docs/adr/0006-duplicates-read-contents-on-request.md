# 0006: Only one command reads file contents, on request

## Status

Accepted, 2026-12-24.

## Context

Names and sizes cannot prove that two files are identical. Reading them can take
hours, load shared storage, and bring back files that were moved to tape.

## Decision

- Only `mbi-storage duplicates` reads contents. No other command starts it.
- Files are compared by size, then by a hash of their first and last 64 KiB, then by
  a SHA-256 of the whole file. Only the last step reports a duplicate.
- A file is skipped, and reported, if it changed since the scan.
- Files with no allocated space are never opened, but they are counted. This also
  applies when no file in the snapshot uses space, because all may be on tape.
- Allocated space is checked again before reading, because files can move to tape
  after the scan. Symlinks are not followed.
- Reading uses one thread and can be limited with `--max-read-rate`.

## Consequences

- It can be slow, by design.
- It finds nothing on a filesystem that does not report allocated space.
- A file on tape that keeps some blocks on disk is not recognised, and would be
  recalled. This needs checking on real systems with tape storage.
