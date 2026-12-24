# Changelog

This project follows [Semantic Versioning](https://semver.org/).

## 0.1.0rc1

First release candidate. Not published yet.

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

### Known limits

- Not tested on Lustre, GPFS/Spectrum Scale or NFS.
- A file on tape that keeps some blocks on disk is not recognised, so `duplicates`
  would recall it.
- Space shared by copy-on-write copies is counted for each copy.
- Findings use names and dates only. They never prove that data is unneeded.
- The snapshot and output formats can still change before 1.0. A new version may
  not read older snapshots.
