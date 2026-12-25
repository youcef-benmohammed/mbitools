# Changelog

This project follows [Semantic Versioning](https://semver.org/).

## Unreleased

### Added

- `validation/cluster_test.py` runs every check in one Slurm job.

## 0.1.0

The first version meant for publication. Its features are listed under 0.1.0rc1 below, and its limits
in the [documentation](https://github.com/youcef-benmohammed/mbitools/blob/main/docs/storage/limitations.md).

### Added

- `summary` and `report` show files that hold data but use no space, which may be on
  tape.
- `compare --anonymous`.
- A script that checks Storage on a real filesystem, in `validation/validate.py`.
- Progress in log files, once a minute.

### Changed

- A scan stopped by SIGTERM, for example by Slurm, says that its snapshot is incomplete
  and ends with status 143.
- The snapshot can be on another filesystem that is mounted below the scanned
  directory.
- The JSON of `compare` and other commands gives the exact root, with `root_base64` if
  it is not valid UTF-8.
- The summary of an imported list shows one date, `Listed`.

### Fixed

- `import --help` showed a `find` command that made unusable lists.
- Special characters in the root directory were escaped twice.
- Names that the terminal's character set does not have stopped the output. TSV and
  JSON are now always UTF-8.
- Damaged or crafted snapshots could end with a Python traceback.
- Impossible numbers in an imported list could end with an unclear message.
- `duplicates` could follow a file that was still being written without end.
- Hard-linked special files were counted as the file type of their name.
- An unfinished report was not described as incomplete.
- System errors show the reason and the path without Python's notation.

### Tested on

- ext4, XFS, btrfs, tmpfs, overlay, FUSE, NFS 3 and 4.2, and Lustre 2.17.90 with HSM,
  all in virtual machines. Not on GPFS, a tape library or a production cluster.
- Slurm 23.11, including cancelled and timed-out jobs.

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
