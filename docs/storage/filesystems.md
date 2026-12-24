# Filesystem support

Storage uses standard Linux file operations and does not depend on the type of
filesystem. That is a design goal, not proof that every filesystem works.

## What has been tested

| Filesystem | Version | Correct results | Offline files |
|---|---|---|---|
| ext4, XFS, tmpfs | Linux 6.18 | Tested | Not applicable |
| btrfs, with and without compression | Linux 6.18 | Tested | Not applicable |
| overlay, FUSE (bindfs) | Linux 6.18 | Tested | Not applicable |
| NFS 3 and 4.2 | Linux 6.8, client and server on one computer | Tested | **Not tested** |
| NFS 4 on a Slurm cluster | Linux 6.1 client, unknown server | Tested | **Not tested** |
| Lustre | 2.17.90, client and servers in one virtual machine | Tested | Tested with HSM, without tape |
| **GPFS/Spectrum Scale** | | **Not tested** | **Not tested** |
| Others | | Not tested | Not tested |

"Tested" means that every check of the [validation](validation.md) passed on a real
filesystem of that type. **Only the NFS 4 line comes from a real cluster**, and from one
directory on it. Versions, load and settings differ elsewhere: run the same checks on
yours.

## What is detected

| Capability | How | If unavailable |
|---|---|---|
| Filesystem type and mount options | Linux mount table | Recorded as unknown |
| Nested filesystems | Device numbers and mount table | Device numbers only |
| Reading a directory without updating its access time | Tried on directories you own | Opened normally |
| Allocated space | Whether any file reports some | Warning, and ranking by apparent size |
| Offline files, for `duplicates` and `summary` | Space used, and the Lustre layout | [Not read when in doubt](hsm-safety.md), but some systems hide it |

If scanning is too slow or not allowed, `mbi-storage import` can read a list made by
GNU find instead.

The Lustre layout is the only information specific to one filesystem. There are
**no filesystem-specific optimizations**. See
[decision 0005](../adr/0005-filesystem-portability.md) for how they can be added.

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
- Threads help only when the storage answers slowly. [Measurements](performance.md#threads).
