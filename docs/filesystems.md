# Filesystem support

Storage uses standard Linux file operations and does not depend on the type of
filesystem. That is a design goal, not proof that every filesystem works.

## What has been tested

| Filesystem | Status |
|---|---|
| ext4 | Automated tests |
| tmpfs, overlay, bind mounts | Checked manually |
| Lustre, GPFS/Spectrum Scale, NFS, others | **Not tested yet**; see the [validation checklist](hpc-validation.md) |

## What is detected

| Capability | How | If unavailable |
|---|---|---|
| Filesystem type and mount options | Linux mount table | Recorded as unknown |
| Nested filesystems | Device numbers and mount table | Device numbers only |
| Reading a directory without updating its access time | Tried on directories you own | Opened normally |
| Allocated space | Whether any file reports some | Warning, and ranking by apparent size |
| Offline files, only for `duplicates` | Space used, and the Lustre layout | [Not read when in doubt](offline-files.md), but some systems hide it |

If scanning is too slow or not allowed, `mbi-storage import` can read a list made by
GNU find instead.

The Lustre layout is the only information specific to one filesystem. There are
**no filesystem-specific optimizations**. See
[decision 0005](adr/0005-filesystem-portability.md) for how they can be added.

## How to read the numbers

- **Allocated** is the space reported by the filesystem. Its meaning varies: it may
  or may not include compression, replication or data moved to tape. It can differ
  from your quota.
- **Apparent** is the total length of files and symlinks. Sparse files can make it
  much larger than the allocated space.
- A file with several hard links is counted once, under its first path in byte
  order.
- Blocks shared by copy-on-write copies cannot be detected, so they are counted for
  each copy.
- A scan is not instantaneous. Files that change during it can make totals
  inconsistent.

## Snapshot directories

Some filesystems expose old versions of files in directories such as `.snapshot`
or `.snapshots`. If they are not separate mounts or devices, they are counted. Skip
them with `--exclude`, for example `--exclude '.snapshot*'`.

## Known limits

- Paths longer than the Linux limit of 4,096 bytes are reported as errors.
- Python's global interpreter lock limits the benefit of threads. On a fast
  local disk, one thread was 7 times faster than the default of four (610,000 entries:
  5 s and 40 s). With a simulated delay, more threads were faster. The best default
  for real shared storage has not been measured.
