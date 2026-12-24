# Command reference

`mbi-storage COMMAND --help` shows the same options. Sizes accept `K`, `M`, `G` and
`T`, which are powers of 1024.

| Command | Reads | Creates |
|---|---|---|
| [`scan`](#scan) | Metadata of a directory tree | A snapshot |
| [`import`](#import) | A list made by GNU find | A snapshot |
| [`summary`](#summary) | A snapshot | |
| [`findings`](#findings) | A snapshot | |
| [`report`](#report) | A snapshot | An HTML page |
| [`compare`](#compare) | Two snapshots | |
| [`duplicates`](#duplicates) | A snapshot, and **file contents** | |

No command changes or deletes scanned files. Files are created only with `-o`, only
readable by you, and never replace an existing file.

## scan

```text
mbi-storage scan ROOT -o SNAPSHOT [--threads N] [--max-rate N] [--exclude PATTERN]
```

| Option | Meaning |
|---|---|
| `-o`, `--output` | Snapshot to create, outside `ROOT` or on another filesystem |
| `--threads N` | Directories to read at the same time, from 1 to 64. Default: 4. Use 1 on a local disk |
| `--max-rate N` | Limit on metadata operations per second, for all threads together |
| `--exclude PATTERN` | Skip files and directories whose **name** matches a shell pattern. Can be repeated |

Symbolic links are recorded, not followed. Other filesystems are listed as not
included.

## import

```text
mbi-storage import LIST -o SNAPSHOT
```

`LIST` is a file, or `-` for standard input. It must be made with:

```bash
find /absolute/path -xdev -printf '%y %s %b %T@ %U %G %D %i %n %u %p\0' > LIST
```

Ages are measured from the modification date of the list.

## Options of several commands

| Option | Commands | Meaning |
|---|---|---|
| `--format text`, `json` or `tsv` | All that print a result | Default: text |
| `--top N` | All that print a result, `report` | Paths to list in each section. Default: 20 |
| `--anonymous` | All that print a result, `report` | Replace path and user names with codes |

## summary

```text
mbi-storage summary SNAPSHOT
```

Totals, files that may be offline, items not included, projects, largest directories
and files, file types, ages and owners.

## findings

```text
mbi-storage findings SNAPSHOT [--min-size SIZE] [--older-than DAYS]
```

| Option | Meaning |
|---|---|
| `--min-size SIZE` | Leave out smaller items. Default: 1M |
| `--older-than DAYS` | Age of data suggested for archiving. Default: 365 |

[Each rule is explained here](findings.md).

## report

```text
mbi-storage report SNAPSHOT -o PAGE [--min-size SIZE] [--older-than DAYS]
```

One HTML page with the summary and the findings. It loads nothing from the internet.

## compare

```text
mbi-storage compare BEFORE AFTER [--depth N]
```

| Option | Meaning |
|---|---|
| `--depth N` | Directory levels to compare. Default: 3 |

A warning appears if the snapshots have different roots or exclusions, are in the
wrong order, or are incomplete. With `--format tsv`, warnings go to standard error.

## duplicates

```text
mbi-storage duplicates SNAPSHOT [--min-size SIZE] [--max-read-rate SIZE]
                                [--include-partial] [--include-offline]
```

**This reads files.** [Read the HSM safety guide first](hsm-safety.md) if any
data may be on tape.

| Option | Meaning |
|---|---|
| `--min-size SIZE` | Ignore smaller files. Default: 1M |
| `--max-read-rate SIZE` | Limit on bytes read per second |
| `--include-partial` | Also read files that use less space than their size. Normal for sparse and compressed files, but **may recall others from tape** |
| `--include-offline` | Also read files that seem offline. **Can recall them from tape** |

## Exit status

| Status | Meaning |
|---|---|
| 0 | Success |
| 1 | Failure, with a message |
| 2 | Invalid command or option |
| 3 | Finished, but some items could not be read, or reading stopped after a possible recall |
| 130 | Interrupted with Ctrl+C |
| 143 | Stopped with SIGTERM, for example by a batch system |

## Output formats

**Text** is for people and can change in any version.

**TSV** has one header line. Sizes are in bytes. Unusual characters in names are
written as codes such as `\n`.

**JSON** starts with `format` and `format_version`. New fields can be added without a
new version, and a field is only removed or changed with one. `scan` describes the
scan. Names that are not valid UTF-8 are escaped in `path`, with the exact bytes in
`path_base64`.
