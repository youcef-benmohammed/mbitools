# Troubleshooting

## Messages

**`the output must be outside the scanned directory, or on another filesystem`**
The snapshot would change the directory that it describes. Choose another directory
with `-o`.

**`the output already exists and is never replaced`**
Storage never overwrites a file. Choose another name, or remove the old file yourself.

**`the scan did not finish, so its totals are unusable`**
The scan was cancelled, ran out of time or space, or is still running. Remove the
snapshot and scan again.

**`N items could not be read; totals are incomplete`** (status 3)
Usually directories that you may not open. `summary` lists them under "Not included".
Ask their owner, or an administrator, for a scan.

**`snapshot format N is not supported`**
The snapshot was made by another version. Use that version, or scan again.

**`the snapshot is damaged`** or **`cannot read snapshot`**
The file was changed, or copied only in part. Compare its size with the original.

**`record N: ...`** from `import`
The list was not made with the exact `find` command in the
[deployment guide](hpc-deployment.md#without-a-scan), or was cut short. GNU find is
needed: the versions in macOS and BusyBox do not have `-printf`.

**`No space left on device`** or **`Disk quota exceeded`**
Remove the incomplete snapshot and write it to another filesystem.

## Results

**The total differs from `du`.** Compare with `du -s --block-size=1`. Remaining
differences usually come from files that changed, directories that one of the two could
not read, other filesystems (use `du -x`), or excluded names.

**The total differs from my quota.** Quotas can count replication, compression, other
directories, or files owned by your group. Storage reports what the filesystem says for
each file in one directory tree.

**A finding is wrong.** Rules use names and dates only.
[Each rule has known limits](findings.md).

**`duplicates` finds nothing.** Read the lines about files that were not read. Sparse
and compressed files need `--include-partial`. Before you use it, make sure that they
are [not on tape](hsm-safety.md).

**`duplicates` ends with status 3.** Some files changed since the scan, could not be
read, or a possible recall stopped the reading. The output says which.

**Anonymous codes changed.** They are different in each run, on purpose.

## Speed

**The scan is slow on a local disk.** Use `--threads 1`.

**The scan is slow on shared storage.** The storage may be busy. Do not raise
`--threads` without [measuring](performance.md) and asking.

**There is no progress in the log.** It is written once a minute, after the first
minute.

## Characters

Unusual characters are shown as codes such as `\n` or `\xff`. This is deliberate:
they could otherwise change what your terminal shows. JSON output keeps the exact name.

## Report a problem

[Open an issue](https://github.com/youcef-benmohammed/mbitools/issues) with the output
of `mbi-storage --version`, the type of filesystem, the command and the message.
**Remove paths and user names first.** For a security problem, follow the
[security policy](../../SECURITY.md) instead.
