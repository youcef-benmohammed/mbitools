# MBITools Storage

Read-only analysis of scientific and HPC storage.

It answers three questions: what uses the space, what is worth reviewing first, and
what has grown since last time. It never deletes or changes your data.

> **Status: beta.** Tested on common Linux filesystems, NFS and Lustre with HSM, in
> virtual machines, and with small synthetic files on the NFS storage of one Slurm
> cluster. GPFS is not tested
> ([details](https://github.com/youcef-benmohammed/mbitools/blob/main/docs/storage/filesystems.md)).

## Install

You need Linux and Python 3.11 or later. See
[Installation](https://github.com/youcef-benmohammed/mbitools/blob/main/docs/storage/installation.md), also for clusters without internet access.

## Use

**1. Scan.** Record the metadata of a directory tree in a snapshot, outside that
directory. File contents are not read:

```bash
mbi-storage scan /data/project -o project.sqlite
```

**2. Analyse.** These commands read only the snapshot, so they are quick and do not
load the storage:

| Command | Shows |
|---|---|
| `mbi-storage summary project.sqlite` | Totals, projects, file types, ages, owners, largest items |
| `mbi-storage findings project.sqlite` | Temporary, intermediate, redundant and inactive data to review |
| `mbi-storage report project.sqlite -o report.html` | Both of the above as one HTML page |
| `mbi-storage compare old.sqlite new.sqlite` | What grew or shrank between two scans |

**3. Confirm duplicates**, if you need to. This is the only command that reads file
contents. If any data may be on tape,
[read this first](https://github.com/youcef-benmohammed/mbitools/blob/main/docs/storage/hsm-safety.md).

```bash
mbi-storage duplicates project.sqlite --min-size 100M --max-read-rate 100M
```

By default, it reads only files that are entirely on disk, and it reports how many it
left out. Files that changed since the scan are skipped. Two files are reported as
duplicates only if their whole contents have the same SHA-256.

Findings are suggestions, never proof that data is safe to delete.
[How findings are made](https://github.com/youcef-benmohammed/mbitools/blob/main/docs/storage/findings.md)
explains each rule and its limits.

Useful options:

- `--format json` or `--format tsv` gives output for other programs. In text and TSV,
  unusual characters in names are escaped. In JSON, names that are not valid UTF-8
  also have a `path_base64` field.
- `--top N` changes how many paths are listed.
- `--anonymous` replaces path and user names with codes, for sharing. File types,
  sizes, dates and the directory structure stay visible. Checksums are left out.

## On shared storage

Scanning requests the metadata of every file, which can slow storage for everyone. Ask
your administrators before scanning millions of files, use a job instead of a login
node, and set a limit:

```bash
mbi-storage scan /data/project -o project.sqlite --max-rate 1000
```

On a local disk, `--threads 1` is several times faster.
[HPC deployment](https://github.com/youcef-benmohammed/mbitools/blob/main/docs/storage/hpc-deployment.md) has a Slurm script, and shows how to use a list
made by GNU find instead of a scan.

## Safety

- Storage never deletes, moves or modifies the data it analyses, and it will not
  offer an option to do so.
- It never follows symlinks or enters other filesystems.
- Only `duplicates` reads file contents. Reading is not always harmless: it can recall
  files from tape. Files that may be offline are left out unless you ask for them, but
  not every storage system lets this be detected.
- Reading directories or files that you do not own can update their access time.
- Snapshots and reports contain paths and user names, which can be sensitive. Only
  you can read these files by default. Anything you share from them can reveal names.

## Documentation

[User guide](https://github.com/youcef-benmohammed/mbitools/blob/main/docs/storage/user-guide.md) ·
[Commands](https://github.com/youcef-benmohammed/mbitools/blob/main/docs/storage/cli.md) ·
[HPC deployment](https://github.com/youcef-benmohammed/mbitools/blob/main/docs/storage/hpc-deployment.md) ·
[HSM safety](https://github.com/youcef-benmohammed/mbitools/blob/main/docs/storage/hsm-safety.md) ·
[Performance](https://github.com/youcef-benmohammed/mbitools/blob/main/docs/storage/performance.md) ·
[Troubleshooting](https://github.com/youcef-benmohammed/mbitools/blob/main/docs/storage/troubleshooting.md) ·
[Known limitations](https://github.com/youcef-benmohammed/mbitools/blob/main/docs/storage/limitations.md) ·
[API](https://github.com/youcef-benmohammed/mbitools/blob/main/docs/storage/api.md)

## License

MIT
