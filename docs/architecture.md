# Architecture of Storage

Storage separates collecting metadata from analysing it. A tree is read once, and
every result comes from the recorded snapshot.

```text
scan (scanner.py)  ──┐
                     ├─ records.py ─> snapshot.py ─> view.py ─┬─ summary.py ──┐
import (listing.py) ─┘                (SQLite)                ├─ findings.py ─┼─> output.py, report.py
                                                              ├─ compare.py ──┤
                                      scanned files ────────> └─ duplicates.py┘
```

| Module | Role |
|---|---|
| `scanner.py`, `filesystem.py` | Read metadata with standard Linux operations and detect what the filesystem supports |
| `listing.py` | Read metadata from a list made by GNU find |
| `records.py` | The contract between sources and snapshots |
| `snapshot.py` | Write and check snapshots, which are SQLite files |
| `view.py` | Totals, hard links, paths and anonymous names, shared by every analysis |
| `summary.py`, `findings.py`, `compare.py` | Analyses that use only the snapshot |
| `duplicates.py` | The only code that reads file contents |
| `residency.py` | Decide whether a file is on disk, before it is read |
| `output.py`, `report.py` | Text, JSON, TSV and HTML. Untrusted names are escaped here |
| `cli.py` | Commands, options and exit codes |

The reasons are in the [architecture decisions](adr/README.md), especially
[0002](adr/0002-storage-is-permanently-read-only.md) (read-only) and
[0005](adr/0005-filesystem-portability.md) (filesystems).
