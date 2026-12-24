"""Show what changed between two snapshots of the same directory."""

from dataclasses import dataclass

from mbitools_storage.records import ROOT_ID
from mbitools_storage.snapshot import read_metadata
from mbitools_storage.view import Paths, Usage, View


@dataclass(frozen=True, slots=True)
class Change:
    """Usage of one directory in each snapshot. None means that it did not exist."""

    path: bytes  # Relative to the root. Empty for the root itself.
    before: Usage | None
    after: Usage | None


@dataclass(frozen=True, slots=True)
class Comparison:
    before: dict[str, object]
    after: dict[str, object]
    warnings: list[str]
    depth: int
    total: Change
    changed_count: int
    changes: list[Change]


def size_change(change: Change, *, allocated: bool = True) -> int:
    """Return the difference in bytes."""

    def size(usage: Usage | None) -> int:
        if usage is None:
            return 0
        return usage.allocated_bytes if allocated else usage.apparent_bytes

    return size(change.after) - size(change.before)


def compare(before: View, after: View, *, depth: int = 3, top: int = 20) -> Comparison:
    """Compare directories down to ``depth`` levels below the root."""
    old, new = _usage(before, depth), _usage(after, depth)
    changes = [
        Change(path, old.get(path), new.get(path))
        for path in old.keys() | new.keys()
        if path and old.get(path) != new.get(path)
    ]
    allocated = before.allocation_reported and after.allocation_reported
    changes.sort(key=lambda c: (-abs(size_change(c, allocated=allocated)), c.path))
    return Comparison(
        before=before.metadata,
        after=after.metadata,
        warnings=_warnings(before, after),
        depth=depth,
        total=Change(b"", old[b""], new[b""]),
        changed_count=len(changes),
        changes=changes[:top],
    )


def _usage(view: View, depth: int) -> dict[bytes, Usage]:
    directories = view.directories
    levels: dict[int, tuple[int, bytes]] = {0: (0, b"")}
    result = {b"": directories.usage(0)}
    for position, (name,) in enumerate(
        view.db.execute("SELECT name FROM directories ORDER BY id")
    ):
        if position == 0:
            continue
        parent = levels.get(directories.parents[position])
        if parent is not None and parent[0] < depth:
            shown = view.paths.display(name)
            path = parent[1] + b"/" + shown if parent[1] else shown
            levels[position] = parent[0] + 1, path
            result[path] = directories.usage(position)
    return result


def _root(view: View) -> bytes:
    return Paths(view.db).directory(ROOT_ID)


def _warnings(before: View, after: View) -> list[str]:
    warnings = []
    # Not View.metadata, which leaves out some values when it is anonymous.
    old, new = read_metadata(before.db), read_metadata(after.db)
    if _root(before) != _root(after):
        warnings.append("The snapshots have different roots.")
    if old.get("exclude") != new.get("exclude"):
        warnings.append("The scans used different exclusions.")
    if str(old.get("started_at")) > str(new.get("started_at")):
        warnings.append("The first snapshot is newer than the second one.")
    errors = "SELECT COUNT(*) FROM omissions WHERE reason = 'error'"
    if any(view.db.execute(errors).fetchone()[0] for view in (before, after)):
        warnings.append(
            "Some items could not be read, so some changes may only reflect access."
        )
    return warnings
