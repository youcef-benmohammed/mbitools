# MBITools Storage

Read-only analysis of scientific and HPC storage.

> **Status: release candidate, not published.** The snapshot and output formats can
> change before 1.0. It has not been tested on Lustre, GPFS or NFS
> ([details](https://github.com/youcef-benmohammed/mbitools/blob/main/docs/filesystems.md)).

## Install

You need Linux and Python 3.11 or later. From a copy of the repository:

```bash
python -m pip install ./packages/storage
```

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
[read this first](https://github.com/youcef-benmohammed/mbitools/blob/main/docs/offline-files.md).

```bash
mbi-storage duplicates project.sqlite --min-size 100M --max-read-rate 100M
```

By default, it reads only files that are entirely on disk, and it reports how many it
left out. Files that changed since the scan are skipped. Two files are reported as
duplicates only if their whole contents have the same SHA-256.

Findings are suggestions, never proof that data is safe to delete.
[How findings are made](https://github.com/youcef-benmohammed/mbitools/blob/main/docs/findings.md)
explains each rule and its limits.

Useful options:

- `--format json` or `--format tsv` gives output for other programs. In text and TSV,
  unusual characters in names are escaped. In JSON, names that are not valid UTF-8
  also have a `path_base64` field.
- `--top N` changes how many paths are listed.
- `--anonymous` replaces path and user names with codes, for sharing. File types,
  sizes, dates and the directory structure stay visible. Checksums are left out.

## On shared storage

Scanning requests the metadata of every file, which can slow storage for everyone.
Ask your administrators before scanning millions of files, and run the scan as a
job rather than on a login node.

- `--max-rate N` limits metadata operations per second.
- `--threads N` sets how many directories are read at once (default: 4). Use
  `--threads 1` on a local disk, where it can be several times faster. For shared
  storage, [measure it](https://github.com/youcef-benmohammed/mbitools/blob/main/docs/performance.md).
- `--exclude PATTERN` skips files and directories by name.

For example, with Slurm:

```bash
sbatch --cpus-per-task=2 --mem=2G --wrap \
  "mbi-storage scan /data/project -o $HOME/project.sqlite --max-rate 1000"
```

Storage itself does not depend on Slurm.

If your administrators can list the files for you, no scan is needed. Create the list
with GNU find, using an absolute path:

```bash
find /data/project -xdev -printf '%y %s %b %T@ %U %G %D %i %n %u %p\0' > project.list
```

```bash
mbi-storage import project.list -o project.sqlite
```

## Exit status

| Status | Meaning |
|---|---|
| 0 | Success |
| 1 | Failure |
| 2 | Invalid command |
| 3 | Finished, but some items could not be read, or `duplicates` stopped reading some files after a possible recall |
| 130 | Interrupted |

## Incomplete scans

- **Some items could not be read** (status 3): the snapshot is usable, but totals are
  too low. Results carry a warning, and `summary` lists items under "Not included".
  Directories that were only partly read are never called inactive.
- **The scan was interrupted or failed** (status 1 or 130): the snapshot is marked as
  incomplete and every command refuses it. Remove it and scan again. A scan cannot be
  resumed.
- **Files changed during the scan**: a scan is not instantaneous, so totals can be
  slightly inconsistent.
- **Other filesystems and mounts** are not entered. Scan them separately.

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

## License

MIT
