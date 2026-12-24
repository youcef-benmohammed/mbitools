# 0007: Doubt counts against reading a file

## Status

Accepted, 2026-12-24. Replaces the rules on allocated space in
[0006](0006-duplicates-read-contents-on-request.md).

## Context

Decision 0006 skipped files with no allocated space, to avoid recalling them from
tape. This was not enough. Lustre reports one block for released files on purpose
(LU-3864), and HSM on GPFS can keep a stub on disk. Linux has no standard way to ask
whether a file is offline: NFS 4.2 defines an attribute for it, but Linux does not
offer it to programs as far as we know.

## Decision

- `duplicates` reads a file by default only if there is evidence that all of it is on
  disk. Anything else needs an explicit option.
- The evidence is the space used, which is generic, and the Lustre layout, if the
  attribute exists. The type of filesystem is never used.
- Lustre's attribute can move a file to "offline" whatever its space, and can confirm
  that a sparse or compressed file is on disk. It cannot confirm a file that uses one
  block or less.
- Files are checked before they are opened, because opening may start a recall.
- If a doubtful file gains space while it is read, no other doubtful file is read.
- There is no GPFS adapter. It would need a proprietary library that the project
  cannot test. The generic rule covers stubs.

## Consequences

- Sparse and compressed files are not compared by default outside Lustre. This is
  inconvenient, but a missed duplicate costs less than a mass recall.
- Storage that reports full space for offline files is not protected. The
  documentation says so.
- None of this has been tested on a real HSM system.
