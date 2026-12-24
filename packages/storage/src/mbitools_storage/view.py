"""Shared access to a snapshot for every kind of analysis."""

import os
import secrets
import sqlite3
from array import array
from dataclasses import dataclass
from datetime import datetime
from functools import lru_cache
from hashlib import blake2b

from mbitools_storage.filetypes import known_suffix
from mbitools_storage.records import ROOT_ID
from mbitools_storage.snapshot import check_structure, read_metadata

UNKNOWN_TIME = 2**63 - 1
DAY_NS = 86_400 * 10**9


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


def new_key() -> bytes:
    """Return a key for anonymous names. Nobody can guess names without it."""
    return secrets.token_bytes(16)


class Paths:
    """Build full paths from directory identifiers.

    With a ``key``, every name below the root is replaced by a code. The same key gives
    the same codes, and file types stay visible.
    """

    def __init__(self, db: sqlite3.Connection, *, key: bytes | None = None) -> None:
        self._db = db
        self._key = key
        self.directory = lru_cache(maxsize=100_000)(self._directory)

    def _directory(self, id: int) -> bytes:
        names: list[bytes] = []
        current: int | None = id
        while current is not None:
            current, name = self._db.execute(
                "SELECT parent_id, name FROM directories WHERE id = ?", (current,)
            ).fetchone()
            names.append(name if current is None else self.display(name))
        root, *rest = reversed(names)
        if self._key:
            root = b"/ROOT"
        return b"/".join([root.rstrip(b"/"), *rest]) if rest else root

    def entry(self, directory_id: int, name: bytes | None) -> bytes:
        directory = self.directory(directory_id)
        if name is None:
            return directory
        return directory.rstrip(b"/") + b"/" + self.display(name)

    def display(self, name: bytes) -> bytes:
        """Return a name as it may be shown."""
        if not self._key:
            return name
        code = blake2b(name, key=self._key, digest_size=6).hexdigest()
        return code.encode() + known_suffix(name)


@dataclass(frozen=True, slots=True)
class Link:
    """The path that represents an inode with several hard links."""

    path: bytes
    directory_id: int
    name: bytes
    kind: str
    uid: int
    size: int
    allocated: int
    mtime_ns: int | None


class Directories:
    """Usage of every directory, including its descendants.

    Values are stored by position, in increasing order of identifier, so a parent
    always comes before its children.
    """

    def __init__(self, db: sqlite3.Connection, links: list[Link]) -> None:
        count = db.execute("SELECT COUNT(*) FROM directories").fetchone()[0]
        self.ids = array("q")
        self.parents = array("q")
        self.positions: dict[int, int] = {}
        self.files = array("q", bytes(8 * count))
        self.apparent = array("q", bytes(8 * count))
        self.allocated = array("q", bytes(8 * count))
        # Latest modification of any file below, or 0 if there is no file.
        self.newest = array("q", bytes(8 * count))
        self._read(db, links)
        for position in range(count - 1, 0, -1):
            parent = self.parents[position]
            self._add(
                parent,
                self.files[position],
                self.apparent[position],
                self.allocated[position],
            )
            self.newest[parent] = max(self.newest[parent], self.newest[position])

    def _read(self, db: sqlite3.Connection, links: list[Link]) -> None:
        rows = db.execute(
            "SELECT id, parent_id, allocated FROM directories ORDER BY id"
        )
        for position, (id, parent_id, allocated) in enumerate(rows):
            self.ids.append(id)
            self.positions[id] = position
            self.parents.append(-1 if id == ROOT_ID else self.positions[parent_id])
            self.allocated[position] = allocated
        for id, files, apparent, allocated in db.execute(
            "SELECT directory_id, COUNT(*), SUM(size), SUM(allocated) "
            "FROM files WHERE nlink <= 1 GROUP BY directory_id"
        ):
            self._add(self.positions[id], files, apparent, allocated)
        for link in links:
            position = self.positions[link.directory_id]
            self._add(position, 1, link.size, link.allocated)
        for id, newest in db.execute(
            "SELECT directory_id, MAX(COALESCE(mtime_ns, ?)) FROM files "
            "GROUP BY directory_id",
            (UNKNOWN_TIME,),
        ):
            self.newest[self.positions[id]] = newest

    def _add(self, position: int, files: int, apparent: int, allocated: int) -> None:
        self.files[position] += files
        self.apparent[position] += apparent
        self.allocated[position] += allocated

    def __len__(self) -> int:
        return len(self.ids)

    def usage(self, position: int) -> Usage:
        return Usage(
            self.files[position], self.apparent[position], self.allocated[position]
        )


class View:
    """A snapshot with the calculations that several analyses need."""

    def __init__(
        self,
        db: sqlite3.Connection,
        *,
        anonymous: bool = False,
        key: bytes | None = None,
    ) -> None:
        check_structure(db)
        self.db = db
        self.anonymous = anonymous
        self.metadata = read_metadata(db)
        self.paths = Paths(db, key=(key or new_key()) if anonymous else None)
        # The directory record holds the exact bytes of the root.
        self.metadata["root"] = os.fsdecode(self.paths.directory(ROOT_ID))
        if anonymous:
            self.metadata.update(exclude=[], anonymous=True)
        self.links = _hard_links(db, self.paths)
        self.allocation_reported = _allocation_reported(db)
        self.directories = Directories(db, self.links)

    @property
    def size_column(self) -> str:
        """The column that ranks files: allocated space if the filesystem reports it."""
        return "allocated" if self.allocation_reported else "size"

    def rank(self, usage: Usage) -> int:
        """Return the size that orders results."""
        if self.allocation_reported:
            return usage.allocated_bytes
        return usage.apparent_bytes

    @property
    def scan_time_ns(self) -> int | None:
        """When the scan started. Ages are relative to it, so results are repeatable."""
        try:
            started = datetime.fromisoformat(str(self.metadata["started_at"]))
            return int(started.timestamp()) * 10**9
        except (KeyError, ValueError, OverflowError):
            return None


def _hard_links(db: sqlite3.Connection, paths: Paths) -> list[Link]:
    # The first path in byte order represents the inode, so results do not depend on
    # the order in which threads found the links.
    # Real names are compared even when anonymous, for the same totals.
    real = Paths(db)
    first: dict[tuple[int, int], tuple[bytes, Link]] = {}
    rows = db.execute(
        "SELECT device, inode, directory_id, name, kind, uid, size, allocated, "
        "mtime_ns FROM files WHERE nlink > 1"
    )
    for device, inode, directory_id, name, *values in rows:
        path = real.entry(directory_id, name)
        known = first.get((device, inode))
        if known is None or path < known[0]:
            shown = paths.entry(directory_id, name)
            first[device, inode] = path, Link(shown, directory_id, name, *values)
    return [link for _, link in first.values()]


def _allocation_reported(db: sqlite3.Connection) -> bool:
    """Check that the filesystem reports allocation for at least one file."""
    query = "SELECT EXISTS (SELECT 1 FROM files WHERE {})"
    if db.execute(query.format("allocated > 0")).fetchone()[0]:
        return True
    return not db.execute(query.format("size > 0 AND kind = 'file'")).fetchone()[0]
