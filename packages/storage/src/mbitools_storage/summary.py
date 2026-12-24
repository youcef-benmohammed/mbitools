"""Calculate storage totals from a snapshot."""

import heapq
from collections.abc import Iterator
from dataclasses import dataclass

from mbitools_storage.filetypes import classify
from mbitools_storage.residency import BLOCK
from mbitools_storage.view import DAY_NS, UNKNOWN_TIME, Usage, View

AGE_LIMITS = (
    (30, "under 30 days"),
    (90, "30 to 90 days"),
    (365, "90 days to 1 year"),
    (730, "1 to 2 years"),
)
OLDEST = "over 2 years"
UNKNOWN_AGE = "unknown"
_OFFLINE_SIZE = 64 * 1024


@dataclass(frozen=True, slots=True)
class PathUsage:
    path: bytes
    usage: Usage


@dataclass(frozen=True, slots=True)
class ProjectUsage:
    """A directory directly below the root."""

    path: bytes
    usage: Usage
    newest_ns: int | None


@dataclass(frozen=True, slots=True)
class OwnerUsage:
    uid: int
    name: str | None
    usage: Usage


@dataclass(frozen=True, slots=True)
class LabelUsage:
    """Usage of a file type or an age group."""

    label: str
    usage: Usage


@dataclass(frozen=True, slots=True)
class OmittedPath:
    path: bytes
    reason: str
    detail: str


@dataclass(slots=True)
class Summary:
    """Totals of one scan. Each inode is counted once."""

    metadata: dict[str, object]
    total: Usage
    maybe_offline: Usage
    directory_count: int
    allocation_reported: bool
    omission_counts: dict[str, int]
    omissions: list[OmittedPath]
    project_count: int
    projects: list[ProjectUsage]
    directories: list[PathUsage]
    files: list[PathUsage]
    types: list[LabelUsage]
    ages: list[LabelUsage]
    owners: list[OwnerUsage]


def summarize(view: View, top: int = 20) -> Summary:
    """Summarize a snapshot, listing at most ``top`` paths per section."""
    query = "SELECT reason, COUNT(*) FROM omissions GROUP BY reason"
    counts = dict(view.db.execute(query))
    projects = _projects(view)
    types, ages = _types_and_ages(view)
    return Summary(
        metadata=view.metadata,
        total=view.directories.usage(0),
        maybe_offline=_maybe_offline(view),
        directory_count=len(view.directories),
        allocation_reported=view.allocation_reported,
        omission_counts={
            r: counts.get(r, 0) for r in ("error", "boundary", "excluded")
        },
        omissions=_omissions(view, top),
        project_count=len(projects),
        projects=projects[:top],
        directories=_largest_directories(view, top),
        files=_largest_files(view, top),
        types=types,
        ages=ages,
        owners=_owners(view),
    )


def _maybe_offline(view: View) -> Usage:
    """Usage of files that hold data but use at most one block, like files on tape.

    Small files are left out, because some filesystems store them with the metadata.
    """
    if not view.allocation_reported:
        return Usage()
    links = [link for link in view.links if link.kind == "file"]
    count, apparent, allocated = view.db.execute(
        "SELECT COUNT(*), TOTAL(size), TOTAL(allocated) FROM files WHERE kind = 'file' "
        "AND nlink <= 1 AND size >= ? AND allocated <= ?",
        (_OFFLINE_SIZE, BLOCK),
    ).fetchone()
    usage = Usage(count, int(apparent), int(allocated))
    for link in links:
        if link.size >= _OFFLINE_SIZE and link.allocated <= BLOCK:
            usage.add(1, link.size, link.allocated)
    return usage


def _by_size(item: tuple[int, PathUsage]) -> tuple[int, bytes]:
    """Sort key: decreasing size, then path, so that ties have a fixed order."""
    return -item[0], item[1].path


def _projects(view: View) -> list[ProjectUsage]:
    directories = view.directories
    projects = []
    for i, parent in enumerate(directories.parents):
        if parent == 0:
            path = view.paths.directory(directories.ids[i])
            newest = directories.newest[i]
            known = newest if newest not in (0, UNKNOWN_TIME) else None
            projects.append(ProjectUsage(path, directories.usage(i), known))
    return sorted(projects, key=lambda p: (-view.rank(p.usage), p.path))


def _largest_directories(view: View, top: int) -> list[PathUsage]:
    directories = view.directories
    sizes = directories.allocated if view.allocation_reported else directories.apparent
    # Build paths only for directories that can be in the result, ties included.
    threshold = min(heapq.nlargest(top, sizes), default=0)
    candidates = (
        (
            size,
            PathUsage(view.paths.directory(directories.ids[i]), directories.usage(i)),
        )
        for i, size in enumerate(sizes)
        if size >= threshold
    )
    return [item for _, item in heapq.nsmallest(top, candidates, key=_by_size)]


def _largest_files(view: View, top: int) -> list[PathUsage]:
    column = view.size_column
    # Hard-linked files are ranked separately, once per inode.
    smallest = view.db.execute(
        f"SELECT MIN({column}) FROM (SELECT {column} FROM files WHERE nlink <= 1 "  # noqa: S608
        f"ORDER BY {column} DESC LIMIT ?)",
        (top,),
    ).fetchone()[0]
    rows = view.db.execute(
        "SELECT directory_id, name, size, allocated FROM files "  # noqa: S608
        f"WHERE nlink <= 1 AND {column} >= ?",
        (smallest or 0,),
    )

    def candidates() -> Iterator[tuple[int, PathUsage]]:
        for directory_id, name, size, allocated in rows:
            usage = Usage(1, size, allocated)
            path = view.paths.entry(directory_id, name)
            yield view.rank(usage), PathUsage(path, usage)
        for link in view.links:
            usage = Usage(1, link.size, link.allocated)
            yield view.rank(usage), PathUsage(link.path, usage)

    return [item for _, item in heapq.nsmallest(top, candidates(), key=_by_size)]


def _types_and_ages(view: View) -> tuple[list[LabelUsage], list[LabelUsage]]:
    types: dict[str, Usage] = {}
    ages = {label: Usage() for _, label in AGE_LIMITS}
    ages |= {OLDEST: Usage(), UNKNOWN_AGE: Usage()}
    now = view.scan_time_ns
    limits = [((now or 0) - days * DAY_NS, label) for days, label in AGE_LIMITS]

    def age(mtime_ns: int | None) -> str:
        if now is None or mtime_ns is None:
            return UNKNOWN_AGE
        for limit, label in limits:
            if mtime_ns > limit:
                return label
        return OLDEST

    def label_of(name: bytes, kind: str) -> str:
        return classify(name).label if kind == "file" else "Symlink or special file"

    rows = view.db.execute(
        "SELECT name, kind, size, allocated, mtime_ns FROM files WHERE nlink <= 1"
    )
    for name, kind, size, allocated, mtime_ns in rows:
        label = label_of(name, kind)
        types.setdefault(label, Usage()).add(1, size, allocated)
        ages[age(mtime_ns)].add(1, size, allocated)
    for link in view.links:
        label = label_of(link.name, link.kind)
        types.setdefault(label, Usage()).add(1, link.size, link.allocated)
        ages[age(link.mtime_ns)].add(1, link.size, link.allocated)

    by_size = sorted(types.items(), key=lambda t: (-view.rank(t[1]), t[0]))
    return (
        [LabelUsage(label, usage) for label, usage in by_size],
        [LabelUsage(label, usage) for label, usage in ages.items() if usage.files],
    )


def _owners(view: View) -> list[OwnerUsage]:
    owners = {
        uid: OwnerUsage(uid, name, Usage())
        for uid, name in view.db.execute("SELECT uid, name FROM owners")
    }

    def usage(uid: int) -> Usage:
        return owners.setdefault(uid, OwnerUsage(uid, None, Usage())).usage

    for uid, files, apparent, allocated in view.db.execute(
        "SELECT uid, COUNT(*), SUM(size), SUM(allocated) "
        "FROM files WHERE nlink <= 1 GROUP BY uid"
    ):
        usage(uid).add(files, apparent, allocated)
    for uid, allocated in view.db.execute(
        "SELECT uid, SUM(allocated) FROM directories GROUP BY uid"
    ):
        usage(uid).add(0, 0, allocated)
    for link in view.links:
        usage(link.uid).add(1, link.size, link.allocated)

    ordered = sorted(owners.values(), key=lambda o: (-view.rank(o.usage), o.uid))
    if view.anonymous:
        return [
            OwnerUsage(number, f"user-{number}", owner.usage)
            for number, owner in enumerate(ordered, 1)
        ]
    return ordered


def _omissions(view: View, top: int) -> list[OmittedPath]:
    order = {"error": 0, "boundary": 1, "excluded": 2}
    rows = view.db.execute("SELECT directory_id, name, reason, detail FROM omissions")
    items = (
        OmittedPath(view.paths.entry(directory_id, name), reason, detail)
        for directory_id, name, reason, detail in rows
    )
    return heapq.nsmallest(top, items, key=lambda o: (order.get(o.reason, 3), o.path))
