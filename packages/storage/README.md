# MBITools Storage

Read-only analysis of scientific and HPC storage.

> **Status: early development, not released.** The snapshot and output formats can
> change. It has not been tested on Lustre, GPFS or NFS
> ([details](https://github.com/youcef-benmohammed/mbitools/blob/main/docs/filesystems.md)).

## Install

You need Linux and Python 3.11 or later. From a copy of the repository:

```bash
python -m pip install ./packages/storage
```

## Use

Record the metadata of a directory tree in a snapshot, outside that directory:

```bash
mbi-storage scan /data/project -o project.sqlite
```

Then read the snapshot as often as you like, without touching the storage again:

```bash
mbi-storage summary project.sqlite
```

See what may be worth reviewing, such as temporary files, pipeline work directories,
possible duplicates and inactive data:

```bash
mbi-storage findings project.sqlite
```

Findings are suggestions, never proof that data is safe to delete.
[How findings are made](https://github.com/youcef-benmohammed/mbitools/blob/main/docs/findings.md)
explains each rule and its limits.

Add `--anonymous` to replace path and user names with codes before sharing results.
Add `--format json` or `--format tsv` for other programs, and `--top N` to change
the number of paths listed. In text and TSV, unusual characters in file names are
escaped. In JSON, names that are not valid UTF-8 also have a `path_base64` field.

## On shared storage

Scanning requests the metadata of every file, which can slow storage for everyone.
Ask your administrators before scanning millions of files, and run the scan as a
job rather than on a login node.

- `--max-rate N` limits metadata operations per second.
- `--threads N` sets how many directories are read at once (default: 4). Use
  `--threads 1` on a local disk, where it is usually faster.
- `--exclude PATTERN` skips files and directories by name.

For example, with Slurm:

```bash
sbatch --cpus-per-task=2 --mem=2G --wrap \
  "mbi-storage scan /data/project -o $HOME/project.sqlite --max-rate 1000"
```

Storage itself does not depend on Slurm.

## Exit status

| Status | Meaning |
|---|---|
| 0 | Success |
| 1 | Failure |
| 2 | Invalid command |
| 3 | The scan finished, but some items could not be read |
| 130 | Interrupted |

## Safety

- Storage never deletes, moves or modifies the data it analyses, and it will not
  offer an option to do so.
- It never reads file contents, follows symlinks or enters other filesystems.
- Listing a directory you do not own can update its access time.
- Snapshots contain paths and user names, which can be sensitive. Only you can read
  the file by default, but `summary` prints them.

## License

MIT
