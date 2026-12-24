# Changelog

This project follows [Semantic Versioning](https://semver.org/).

## 0.1.0rc2

Not published. It replaces 0.1.0rc1, which was never published either.

### Safety

- `duplicates` reads only files that are entirely on disk. In 0.1.0rc1 it would have
  recalled released Lustre files, because Lustre reports one block for them, not zero.
- Lustre's released flag is read without opening the file.
- `--include-partial` and `--include-offline` allow doubtful files to be read.
- With `--include-partial`, a file that gains space while it is read stops the reading
  of other doubtful files.
- `--threads` accepts at most 64.

### Performance

- A benchmark for shared storage is in `benchmarks/scan_threads.py`.

### Known limits

- Tested only on local filesystems. HSM behaviour was only simulated.
- Offline files are recognised by the space they use and, on Lustre, by their layout.
  Storage that hides this, for example behind NFS, cannot be detected.
- A file can move to tape between the check and the read.
- By default, `duplicates` does not compare sparse or compressed files, except on
  Lustre.
- Space shared by copy-on-write copies is counted for each copy.
- Findings use names and dates only. They never prove that data is unneeded.
- The snapshot and output formats can still change before 1.0. A new version may
  not read older snapshots.

## 0.1.0rc1

First release candidate. Never published.

### Features

- `mbi-storage scan` records the metadata of a directory tree in a snapshot.
- `mbi-storage summary` shows totals, projects, largest directories and files, file
  types, ages and owners as text, JSON or TSV.
- `mbi-storage findings` suggests temporary, intermediate, redundant, inactive and
  inefficiently stored data to review.
- `--anonymous` hides path and user names in results.
- `mbi-storage report` creates a self-contained HTML page.
- `mbi-storage duplicates` confirms duplicates by reading files, on request only.
- `mbi-storage compare` shows what changed between two snapshots.
- `mbi-storage import` creates a snapshot from a list made by GNU find.
