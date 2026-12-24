"""Confirm duplicates by reading files. This is the only code that reads contents."""

import hashlib
import os
import stat
import time
from collections.abc import Callable, Iterable, Iterator
from dataclasses import dataclass
from itertools import groupby
from typing import NamedTuple

from mbitools_storage.snapshot import to_signed
from mbitools_storage.view import Paths, Usage, View

_EDGE = 64 * 1024
_CHUNK = 4 * 1024**2
_FLAGS = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC


@dataclass(frozen=True, slots=True)
class DuplicateGroup:
    """Files with identical contents. ``extra`` is the usage of all but one."""

    sha256: str
    size: int
    paths: list[bytes]
    extra: Usage


@dataclass(frozen=True, slots=True)
class SkippedFile:
    path: bytes
    reason: str


@dataclass(slots=True)
class Duplicates:
    metadata: dict[str, object]
    min_size: int
    unallocated_count: int
    files_compared: int
    bytes_read: int
    group_count: int
    extra: Usage
    groups: list[DuplicateGroup]
    skipped_count: int
    skipped: list[SkippedFile]


class _Candidate(NamedTuple):
    path: bytes  # The real path, used to open the file.
    shown: bytes
    size: int
    allocated: int
    mtime_ns: int | None
    device: int
    inode: int


class _Skipped(Exception):
    """A file cannot be compared."""


class _Reader:
    """Read files that have not changed since the scan."""

    def __init__(self, max_bytes_per_second: int | None) -> None:
        self._limit = max_bytes_per_second
        self._started = time.monotonic()
        self.bytes_read = 0

    def _count(self, amount: int) -> None:
        self.bytes_read += amount
        if self._limit:
            due = self._started + self.bytes_read / self._limit
            if (delay := due - time.monotonic()) > 0:
                time.sleep(delay)

    def _open(self, file: _Candidate) -> int:
        try:
            try:
                descriptor = os.open(file.path, _FLAGS | os.O_NOATIME)
            except PermissionError:
                descriptor = os.open(file.path, _FLAGS)
        except OSError as error:
            raise _Skipped(error.strerror or "cannot be opened") from error
        self._check(file, descriptor)
        return descriptor

    @staticmethod
    def _check(file: _Candidate, descriptor: int) -> None:
        info = os.fstat(descriptor)
        same = (
            stat.S_ISREG(info.st_mode)
            and info.st_size == file.size
            and info.st_mtime_ns == file.mtime_ns
            and to_signed(info.st_ino) == file.inode
        )
        if not same:
            os.close(descriptor)
            raise _Skipped("changed since the scan")

    def edges(self, file: _Candidate) -> bytes:
        """Hash the start and end, which is enough to tell most files apart."""
        descriptor = self._open(file)
        try:
            data = os.pread(descriptor, _EDGE, 0)
            data += os.pread(descriptor, _EDGE, max(0, file.size - _EDGE))
        except OSError as error:
            raise _Skipped(error.strerror or "cannot be read") from error
        finally:
            os.close(descriptor)
        self._count(len(data))
        return hashlib.sha256(data).digest()

    def contents(self, file: _Candidate) -> bytes:
        """Hash the whole file."""
        digest = hashlib.sha256()
        total = 0
        descriptor = self._open(file)
        try:
            while data := os.read(descriptor, _CHUNK):
                digest.update(data)
                total += len(data)
                self._count(len(data))
            changed = os.fstat(descriptor).st_mtime_ns != file.mtime_ns
        except OSError as error:
            raise _Skipped(error.strerror or "cannot be read") from error
        finally:
            os.close(descriptor)
        if changed or total != file.size:
            raise _Skipped("changed while it was read")
        return digest.digest()


def find_duplicates(
    view: View,
    *,
    top: int = 20,
    min_size: int = 1024**2,
    max_bytes_per_second: int | None = None,
) -> Duplicates:
    """Compare the contents of files that have the same size."""
    reader = _Reader(max_bytes_per_second)
    result = Duplicates(view.metadata, min_size, 0, 0, 0, 0, Usage(), [], 0, [])

    def split(
        files: Iterable[_Candidate], key: Callable[[_Candidate], bytes]
    ) -> Iterator[tuple[bytes, list[_Candidate]]]:
        """Group files by a hash, and keep only groups with several files."""
        groups: dict[bytes, list[_Candidate]] = {}
        for file in files:
            try:
                groups.setdefault(key(file), []).append(file)
            except _Skipped as reason:
                result.skipped_count += 1
                if len(result.skipped) < top:
                    result.skipped.append(SkippedFile(file.shown, str(reason)))
        return ((digest, group) for digest, group in groups.items() if len(group) > 1)

    # Files moved to tape keep their size but use no space here. Reading them would
    # bring them back, which can take hours and fill the filesystem. If no file uses
    # space, all of them may be on tape, so there is no exception for that case.
    result.unallocated_count = view.db.execute(
        "SELECT COUNT(*) FROM files "
        "WHERE kind = 'file' AND size >= ? AND allocated <= 0",
        (max(min_size, 1),),
    ).fetchone()[0]
    groups: list[DuplicateGroup] = []
    for size, candidates in _candidates(view, min_size):
        result.files_compared += len(candidates)
        for _, similar in split(candidates, reader.edges):
            for digest, same in split(similar, reader.contents):
                extra = Usage(
                    len(same) - 1,
                    size * (len(same) - 1),
                    sum(file.allocated for file in same[1:]),
                )
                result.extra.add(
                    extra.files, extra.apparent_bytes, extra.allocated_bytes
                )
                shown = [file.shown for file in same]
                groups.append(DuplicateGroup(digest.hex(), size, shown, extra))
    groups.sort(key=lambda g: (-view.rank(g.extra), g.paths))
    result.group_count = len(groups)
    result.groups = groups[:top]
    result.bytes_read = reader.bytes_read
    return result


def _candidates(view: View, min_size: int) -> Iterator[tuple[int, list[_Candidate]]]:
    """Yield distinct files that share their size, largest sizes first."""
    where = "kind = 'file' AND size >= :minimum AND allocated > 0"
    rows = view.db.execute(
        "SELECT size, directory_id, name, allocated, mtime_ns, device, inode "  # noqa: S608
        f"FROM files WHERE {where} AND size IN ("
        f"SELECT size FROM files WHERE {where} GROUP BY size HAVING COUNT(*) > 1"
        ") ORDER BY size DESC",
        {"minimum": max(min_size, 1)},
    )
    real = Paths(view.db)
    for size, group in groupby(rows, key=lambda row: int(row[0])):
        inodes: dict[tuple[int, int], _Candidate] = {}
        for _, directory_id, name, allocated, mtime_ns, device, inode in group:
            path = real.entry(directory_id, name)
            known = inodes.get((device, inode))
            if known is None or path < known.path:
                shown = view.paths.entry(directory_id, name)
                inodes[device, inode] = _Candidate(
                    path, shown, size, allocated, mtime_ns, device, inode
                )
        if len(inodes) > 1:
            yield size, sorted(inodes.values())
