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
- Symlinks are not followed.
- Which files may be read is decided in [0007](0007-read-only-files-that-are-on-disk.md).
- Reading uses one thread and can be limited with `--max-read-rate`.

## Consequences

- It can be slow, by design.
