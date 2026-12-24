# 0005: Generic scanning first, filesystem-specific sources later

## Status

Accepted, 2026-12-24.

## Context

Storage must work on local disks, Lustre, GPFS/Spectrum Scale, NFS and other
filesystems that Linux presents through standard file operations. Some offer
faster ways to list metadata, but the project cannot test them yet.

## Decision

- The scanner uses only standard Linux operations. It never changes its behaviour
  because of a filesystem's name.
- Capabilities are detected by trying an operation or observing its result, with a
  safe fallback. The filesystem type and mount options are recorded as facts only.
- The extension point is the record stream in `records.py`. Any iterable of
  `Batch` can fill a snapshot, so analysis and reports never depend on the source.
- There is no adapter class or registry. Two sources did not need one.

A source must follow this contract:

1. The root directory has the identifier `ROOT_ID` and its absolute path as name.
2. Every directory appears once, and its identifier is greater than its parent's.
3. Names are the exact bytes used by the filesystem.
4. Sizes are in bytes. `allocated` is what the filesystem reports as used.
5. Hard links share `device` and `inode`, and have `nlink` greater than 1.
6. Owner names come from the machine where the metadata was read.
7. Everything that is skipped or fails is reported as an `Omission`.

## Consequences

- `mbi-storage import`, which reads a list made by GNU find, was the first check of
  this contract. It needed no change to analysis.
- A future source, such as `lfs find` or GPFS policy output, can follow it. If it cannot supply a field, the snapshot format must change.
- The generic scanner may be slower than a specific tool.
- Support is claimed only for filesystems that have been tested. The list is in
  [`docs/filesystems.md`](../storage/filesystems.md).
