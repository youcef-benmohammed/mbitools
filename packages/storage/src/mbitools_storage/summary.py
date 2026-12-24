"""Calculate storage totals from a snapshot."""

import heapq
import sqlite3
from array import array
from collections.abc import Iterator
from dataclasses import dataclass
from functools import lru_cache

from mbitools_storage.records import ROOT_ID
from mbitools_storage.snapshot import check_structure, read_metadata


@dataclass(slots=True)
class Usage:
    """Entries and bytes. ``files`` counts everything that is not a directory."""

    files: int = 0
    apparent_bytes: int = 0
    allocated_bytes: int = 0

    def add(self, files: int, apparent: int, allocated: int) -> None:
        self.files += files
        self.apparent_bytes += apparent
        self.allocated_bytes += allocated


@dataclass(frozen=True, slots=True)
class PathUsage:
    path: bytes
    usage: Usage


@dataclass(frozen=True, slots=True)
class OwnerUsage:
    uid: int
    name: str | None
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
    directory_count: int
    allocation_reported: bool
    omission_counts: dict[str, int]
    omissions: list[OmittedPath]
    directories: list[PathUsage]
    files: list[PathUsage]
    owners: list[OwnerUsage]


def summarize(db: sqlite3.Connection, top: int = 20) -> Summary:
    """Summarize a snapshot, listing at most ``top`` paths per section."""
    check_structure(db)
    paths = _Paths(db)
    links = _hard_links(db, paths)
    allocation_reported = _allocation_reported(db)
    directories = _directory_usage(db, links)
    counts = dict(db.execute("SELECT reason, COUNT(*) FROM omissions GROUP BY reason"))

    def rank(usage: Usage) -> int:
        # If the filesystem does not report allocation, file sizes are all we have.
        return usage.allocated_bytes if allocation_reported else usage.apparent_bytes

    return Summary(
        metadata=read_metadata(db),
        total=directories.get(ROOT_ID),
        directory_count=len(directories),
        allocation_reported=allocation_reported,
        omission_counts={
            r: counts.get(r, 0) for r in ("error", "boundary", "excluded")
        },
        omissions=_omissions(db, paths, top),
        directories=_largest_directories(directories, paths, allocation_reported, top),
        files=_largest_files(db, paths, links, allocation_reported, top),
        owners=sorted(_owners(db, links), key=lambda o: (-rank(o.usage), o.uid)),
    )


class _Paths:
    """Build full paths from directory identifiers."""

    def __init__(self, db: sqlite3.Connection) -> None:
        self._db = db
        self.directory = lru_cache(maxsize=100_000)(self._directory)

    def _directory(self, id: int) -> bytes:
        names: list[bytes] = []
        current: int | None = id
        while current is not None:
            current, name = self._db.execute(
                "SELECT parent_id, name FROM directories WHERE id = ?", (current,)
            ).fetchone()
            names.append(name)
        root, *rest = reversed(names)
        return b"/".join([root.rstrip(b"/"), *rest]) if rest else root

    def entry(self, directory_id: int, name: bytes | None) -> bytes:
        directory = self.directory(directory_id)
        return directory if name is None else directory.rstrip(b"/") + b"/" + name


@dataclass(frozen=True, slots=True)
class _Link:
    """The path that represents an inode with several hard links."""

    path: bytes
    directory_id: int
    uid: int
    size: int
    allocated: int


def _hard_links(db: sqlite3.Connection, paths: _Paths) -> list[_Link]:
    # The first path in byte order represents the inode, so results do not depend on
    # the order in which threads found the links.
    first: dict[tuple[int, int], _Link] = {}
    rows = db.execute(
        "SELECT device, inode, directory_id, name, uid, size, allocated "
        "FROM files WHERE nlink > 1"
    )
    for device, inode, directory_id, name, uid, size, allocated in rows:
        path = paths.entry(directory_id, name)
        known = first.get((device, inode))
        if known is None or path < known.path:
            first[device, inode] = _Link(path, directory_id, uid, size, allocated)
    return list(first.values())


def _allocation_reported(db: sqlite3.Connection) -> bool:
    """Check that the filesystem reports allocation for at least one file."""
    query = "SELECT EXISTS (SELECT 1 FROM files WHERE {})"
    if db.execute(query.format("allocated > 0")).fetchone()[0]:
        return True
    return not db.execute(query.format("size > 0 AND kind = 'file'")).fetchone()[0]


class _DirectoryUsage:
    """Usage of every directory, including its descendants."""

    def __init__(self, count: int) -> None:
        self.ids = array("q")
        self.positions: dict[int, int] = {}
        self.files = array("q", bytes(8 * count))
        self.apparent = array("q", bytes(8 * count))
        self.allocated = array("q", bytes(8 * count))

    def __len__(self) -> int:
        return len(self.ids)

    def add(self, position: int, files: int, apparent: int, allocated: int) -> None:
        self.files[position] += files
        self.apparent[position] += apparent
        self.allocated[position] += allocated

    def at(self, position: int) -> Usage:
        return Usage(
            self.files[position], self.apparent[position], self.allocated[position]
        )

    def get(self, id: int) -> Usage:
        return self.at(self.positions[id])


def _directory_usage(db: sqlite3.Connection, links: list[_Link]) -> _DirectoryUsage:
    count = db.execute("SELECT COUNT(*) FROM directories").fetchone()[0]
    usage = _DirectoryUsage(count)
    parents = array("q")
    rows = db.execute("SELECT id, parent_id, allocated FROM directories ORDER BY id")
    for position, (id, parent_id, allocated) in enumerate(rows):
        usage.ids.append(id)
        usage.positions[id] = position
        parents.append(-1 if parent_id is None else usage.positions[parent_id])
        usage.allocated[position] = allocated

    for id, files, apparent, allocated in db.execute(
        "SELECT directory_id, COUNT(*), SUM(size), SUM(allocated) "
        "FROM files WHERE nlink <= 1 GROUP BY directory_id"
    ):
        usage.add(usage.positions[id], files, apparent, allocated)
    for link in links:
        usage.add(usage.positions[link.directory_id], 1, link.size, link.allocated)

    # A child's identifier is always greater than its parent's.
    for position in range(count - 1, 0, -1):
        usage.add(
            parents[position],
            usage.files[position],
            usage.apparent[position],
            usage.allocated[position],
        )
    return usage


def _by_size(item: tuple[int, PathUsage]) -> tuple[int, bytes]:
    """Sort key: decreasing size, then path, so that ties have a fixed order."""
    return -item[0], item[1].path


def _largest_directories(
    directories: _DirectoryUsage, paths: _Paths, allocation_reported: bool, top: int
) -> list[PathUsage]:
    sizes = directories.allocated if allocation_reported else directories.apparent
    # Build paths only for directories that can be in the result, ties included.
    threshold = min(heapq.nlargest(top, sizes), default=0)
    candidates = (
        (size, PathUsage(paths.directory(directories.ids[i]), directories.at(i)))
        for i, size in enumerate(sizes)
        if size >= threshold
    )
    return [item for _, item in heapq.nsmallest(top, candidates, key=_by_size)]


def _largest_files(
    db: sqlite3.Connection,
    paths: _Paths,
    links: list[_Link],
    allocation_reported: bool,
    top: int,
) -> list[PathUsage]:
    column = "allocated" if allocation_reported else "size"
    # Hard-linked files are ranked separately, once per inode.
    smallest = db.execute(
        f"SELECT MIN({column}) FROM (SELECT {column} FROM files WHERE nlink <= 1 "  # noqa: S608
        f"ORDER BY {column} DESC LIMIT ?)",
        (top,),
    ).fetchone()[0]
    rows = db.execute(
        "SELECT directory_id, name, size, allocated FROM files "  # noqa: S608
        f"WHERE nlink <= 1 AND {column} >= ?",
        (smallest or 0,),
    )

    def candidates() -> Iterator[tuple[int, PathUsage]]:
        for directory_id, name, size, allocated in rows:
            path = paths.entry(directory_id, name)
            value = allocated if allocation_reported else size
            yield value, PathUsage(path, Usage(1, size, allocated))
        for link in links:
            value = link.allocated if allocation_reported else link.size
            yield value, PathUsage(link.path, Usage(1, link.size, link.allocated))

    return [item for _, item in heapq.nsmallest(top, candidates(), key=_by_size)]


def _owners(db: sqlite3.Connection, links: list[_Link]) -> list[OwnerUsage]:
    owners = {
        uid: OwnerUsage(uid, name, Usage())
        for uid, name in db.execute("SELECT uid, name FROM owners")
    }
    for uid, files, apparent, allocated in db.execute(
        "SELECT uid, COUNT(*), SUM(size), SUM(allocated) "
        "FROM files WHERE nlink <= 1 GROUP BY uid"
    ):
        owners[uid].usage.add(files, apparent, allocated)
    for uid, allocated in db.execute(
        "SELECT uid, SUM(allocated) FROM directories GROUP BY uid"
    ):
        owners[uid].usage.add(0, 0, allocated)
    for link in links:
        owners[link.uid].usage.add(1, link.size, link.allocated)
    return list(owners.values())


def _omissions(db: sqlite3.Connection, paths: _Paths, top: int) -> list[OmittedPath]:
    order = {"error": 0, "boundary": 1, "excluded": 2}
    rows = db.execute("SELECT directory_id, name, reason, detail FROM omissions")
    items = (
        OmittedPath(paths.entry(directory_id, name), reason, detail)
        for directory_id, name, reason, detail in rows
    )
    return heapq.nsmallest(top, items, key=lambda o: (order[o.reason], o.path))
