# HSM safety guide: files on tape and other offline storage

Hierarchical storage management (HSM) moves file contents to tape or slower disks. The
file keeps its name and size, and reading it brings the contents back. This **recall**
can take hours, fill the filesystem and occupy tape drives that others need. So
reading is not harmless on HPC storage, even though it changes no data.

## Which commands read contents

| Command | Reads file contents |
|---|---|
| `scan`, `import`, `summary`, `findings`, `report`, `compare` | Never |
| `duplicates` | Yes, with the rules below |

`scan` requests only metadata. That should not recall files, but it can still load the
metadata servers.

## What `duplicates` reads

Before opening a file, and again after opening it, `duplicates` puts it in one of
three groups:

| Group | Evidence | Read |
|---|---|---|
| On disk | It uses at least as much space as its size, or Lustre says it is not released | Yes |
| Partly stored | It uses less space than its size, or its state cannot be read | Only with `--include-partial` |
| Maybe offline | It uses no space or one 512-byte block, or Lustre says it is released | Only with `--include-offline` |

- Sparse and compressed files are normally in the second group. If your filesystem
  compresses data and has no tape storage, `--include-partial` is needed.
- With `--include-partial`, reading stops for this group as soon as a file gains
  space while it is read, because a recall looks like that. One file may already have
  been recalled, and a recall that shows no change in space is not noticed. The exit
  status is 3.
- `--include-offline` has no such stop. **Ask your storage administrators first**: they
  can usually recall many files in a better order.
- The output counts the files of each group that were left out. These counts cover
  only files that have the same size as another file.

## What can be detected

| Storage | Evidence used | Tested on a real system |
|---|---|---|
| Lustre HSM | Released flag in the `lustre.lov` attribute, and space used | **Yes, in a virtual machine**: Lustre 2.17.90 with its POSIX copytool, not a tape library |
| GPFS/Spectrum Scale with HSM | Space used. A migrated file can keep a stub on disk | No |
| NFS | Space used, as reported by the server | No |
| Other systems | Space used | No |

On that Lustre system, a released 10 MB file used one block. Scanning and running
`duplicates` left it released, with and without `--include-partial`, for plain, striped
and progressive layouts, as an ordinary user. Reading it with `cat` did recall it, so
the test could notice a recall. [Details](validation.md#results).

`summary` shows files that hold at least 64 KiB of data but use one block or none, under
"On disk?". It is a quick way to see whether your data has been moved to tape.

**These cases cannot be detected:**

- The server reports the full space for a file that is offline. This is possible with
  NFS and storage appliances, whatever the client asks.
- With replication, a partly recalled file can use as much space as its size.
- A file moves offline between the last check and the read.
- The space used is cached by the client and out of date.

If you do not know how your storage behaves, do not run `duplicates` on data that may
be archived. Ask your administrators, or test it first on one file that you know is
offline, with the steps in the [HPC validation checklist](validation.md).

## Checking a file yourself

These commands do not read contents. On Lustre:

```bash
lfs hsm_state FILE
```

On GPFS/Spectrum Scale, look for `OFFLINE` in the attributes:

```bash
mmlsattr -L FILE
```

On any system, compare the size with the space used:

```bash
stat -c '%s bytes, %b blocks of %B' FILE
```
