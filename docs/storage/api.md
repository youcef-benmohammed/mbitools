# API

Storage is a command-line application. **For other programs, the supported interface is
the commands with `--format json` or `--format tsv`, and their
[exit status](cli.md#exit-status).** The Python modules are internal and can change in
any version.

## From Python

```python
import json
import subprocess

result = subprocess.run(
    ["mbi-storage", "summary", "rnaseq.sqlite", "--format", "json"],
    capture_output=True,
    check=True,
)
summary = json.loads(result.stdout)
assert summary["format_version"] == 1
for project in summary["projects"]:
    print(project["path"], project["allocated_bytes"])
```

`scan` and `duplicates` can end with status 3 and still give a usable result. Do not
use `check=True` for them; accept 0 and 3.

## JSON documents

Every document has these fields:

| Field | Content |
|---|---|
| `format` | `mbitools-storage-summary`, `-findings`, `-duplicates` or `-compare` |
| `format_version` | `1` |
| `scan` | Root, dates, filesystem type, options and version of the scan. For `compare`, this is the first snapshot and `after` is the second |

A usage has `files`, `apparent_bytes` and `allocated_bytes`.

**summary**: `total`, `maybe_offline`, `omission_counts`, `omissions`,
`project_count`, `projects`, `largest_directories`, `largest_files`, `types`, `ages`,
`owners`, `allocation_reported`

**findings**: `rules`, each with its `id`, `category`, `confidence`, `count`, `total`
and `findings`; `unreadable_items`, `min_size_bytes`, `older_than_days`

**duplicates**: `group_count`, `groups` with `sha256`, `size` and `files`;
`not_read` with `partly_stored` and `maybe_offline`; `recall_suspected`, `bytes_read`,
`skipped`

**compare**: `warnings`, `total`, `changed_count` and `changes`, with `before` and
`after` for each. `null` means that the directory did not exist

Lists are limited by `--top`. Counts and totals are not.

## Snapshot files

A snapshot is an SQLite 3 database. Its format is **internal**: a new version can
change it and refuse older files. If you query one anyway, open it read-only and check
`PRAGMA user_version`, which is `1`.

## Other sources of metadata

A new source, for example for a filesystem's own listing tool, provides `Batch` objects
as described in [decision 0005](../adr/0005-filesystem-portability.md). The simplest
way is to produce the [list format](cli.md#import) and use `import`.
