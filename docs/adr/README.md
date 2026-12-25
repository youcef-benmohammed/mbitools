# Architecture decision records

Each record explains one decision that would be costly to reverse. To change a
decision, add a new record that supersedes the old one.

| Record | Status |
|---|---|
| [0001: Monorepo with independent packages](0001-monorepo-with-independent-packages.md) | Accepted |
| [0002: Storage is permanently read-only](0002-storage-is-permanently-read-only.md) | Accepted |
| [0003: Python and minimal dependencies](0003-python-and-minimal-dependencies.md) | Accepted |
| [0004: Snapshot as the analysis boundary](0004-snapshot-as-the-analysis-boundary.md) | Accepted |
| [0005: Generic scanning first, filesystem-specific sources later](0005-filesystem-portability.md) | Accepted |
| [0006: Only one command reads file contents, on request](0006-duplicates-read-contents-on-request.md) | Accepted |
| [0007: Doubt counts against reading a file](0007-read-only-files-that-are-on-disk.md) | Accepted |
| [0008: Four threads until shared storage is measured](0008-conservative-concurrency.md) | Accepted |
| [0009: Monitor observes and never acts](0009-monitor-observes-and-never-acts.md) | Accepted |

New records use these headings: Status, Context, Decision, Consequences.
