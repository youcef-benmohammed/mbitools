"""Confirm duplicates by reading files. This is the only code that reads contents."""

import hashlib
import os
import stat
import time
from collections.abc import Callable, Iterable, Iterator
from dataclasses import dataclass
from itertools import groupby
from typing import NamedTuple

from mbitools_storage.filesystem import open_keeping_atime
from mbitools_storage.residency import Residency, by_space, residency
from mbitools_storage.snapshot import to_signed
from mbitools_storage.view import Paths, Usage, View

_EDGE = 64 * 1024
_CHUNK = 4 * 1024**2
_FLAGS = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC


@dataclass(frozen=True, slots=True)
class DuplicateGroup:
    """Files with identical contents. ``extra`` is the usage of all but one."""

    sha256: str | None  # None when anonymous, because it can identify known data.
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
    not_read: dict[Residency, Usage]  # Left out on purpose, by reason.
    recall_suspected: bool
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


class _NotOnDisk(Exception):
    """Reading a file could recall it from slower storage."""

    def __init__(self, state: Residency) -> None:
        super().__init__(state)
        self.state = state


class _Reader:
    """Read files that have not changed since the scan and are allowed to be read."""

    def __init__(
        self,
        max_bytes_per_second: int | None,
        allowed: Iterable[Residency] = ("on-disk",),
    ) -> None:
        self._allowed = set(allowed)
        self.recall_suspected = False
        self._limit = max_bytes_per_second
        self._chunk = min(_CHUNK, max_bytes_per_second or _CHUNK)
        self._due = 0.0
        self.bytes_read = 0

    def _read(self, descriptor: int, amount: int, offset: int) -> bytes:
        started = time.monotonic()
        data = os.pread(descriptor, amount, offset)
        self.bytes_read += len(data)
        if self._limit:
            # Time spent on anything else must not allow a faster read later.
            self._due = max(self._due, started) + len(data) / self._limit
            if (delay := self._due - time.monotonic()) > 0:
                time.sleep(delay)
        return data

    def check(self, file: _Candidate) -> None:
        """Raise an exception if the file must not be read. This does not open it."""
        state = by_space(file.size, file.allocated)
        if state == "offline" and state not in self._allowed:
            raise _NotOnDisk(state)
        try:
            info = os.lstat(file.path)
        except OSError as error:
            raise _Skipped(error.strerror or "cannot be examined") from error
        self._check(file, file.path, info)

    def _open(self, file: _Candidate) -> int:
        self.check(file)  # Opening can already be enough to start a recall.
        try:
            descriptor = open_keeping_atime(file.path, _FLAGS)
        except OSError as error:
            raise _Skipped(error.strerror or "cannot be opened") from error
        try:
            self._check(file, descriptor, os.fstat(descriptor))
        except OSError as error:
            os.close(descriptor)
            raise _Skipped(error.strerror or "cannot be examined") from error
        except BaseException:
            os.close(descriptor)
            raise
        return descriptor

    def _check(
        self, file: _Candidate, target: bytes | int, info: os.stat_result
    ) -> None:
        same = (
            stat.S_ISREG(info.st_mode)
            and info.st_size == file.size
            and info.st_mtime_ns == file.mtime_ns
            and to_signed(info.st_ino) == file.inode
        )
        if not same:
            raise _Skipped("changed since the scan")
        state = residency(target, info)
        if state not in self._allowed:
            raise _NotOnDisk(state)

    def _notice_recall(self, before: os.stat_result, descriptor: int) -> None:
        """Stop reading doubtful files if this one gained space while it was read."""
        if "offline" in self._allowed or before.st_blocks * 512 >= before.st_size:
            return
        if os.fstat(descriptor).st_blocks > before.st_blocks:
            self.recall_suspected = True
            self._allowed = {"on-disk"}

    def edges(self, file: _Candidate) -> bytes:
        """Hash the start and end, which is enough to tell most files apart."""
        descriptor = self._open(file)
        try:
            before = os.fstat(descriptor)
            data = self._read(descriptor, _EDGE, 0)
            self._notice_recall(before, descriptor)
            data += self._read(descriptor, _EDGE, max(0, file.size - _EDGE))
            self._notice_recall(before, descriptor)
        except OSError as error:
            raise _Skipped(error.strerror or "cannot be read") from error
        finally:
            os.close(descriptor)
        return hashlib.sha256(data).digest()

    def contents(self, file: _Candidate) -> bytes:
        """Hash the whole file."""
        digest = hashlib.sha256()
        total = 0
        descriptor = self._open(file)
        try:
            before = os.fstat(descriptor)
            while data := self._read(descriptor, self._chunk, total):
                self._notice_recall(before, descriptor)
                digest.update(data)
                total += len(data)
                if total > file.size:
                    break  # Still being written, so do not follow the writer.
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
    include_partial: bool = False,
    include_offline: bool = False,
) -> Duplicates:
    """Compare the contents of files that have the same size.

    Only files that are entirely on disk are read, unless the caller accepts that
    partly stored or offline files may be recalled from slower storage.
    """
    allowed: list[Residency] = ["on-disk"]
    if include_partial or include_offline:
        allowed.append("partial")
    if include_offline:
        allowed.append("offline")
    reader = _Reader(max_bytes_per_second, allowed)
    result = Duplicates(
        metadata=view.metadata,
        min_size=min_size,
        not_read={"offline": Usage(), "partial": Usage()},
        recall_suspected=False,
        files_compared=0,
        bytes_read=0,
        group_count=0,
        extra=Usage(),
        groups=[],
        skipped_count=0,
        skipped=[],
    )

    def split(
        files: Iterable[_Candidate], key: Callable[[_Candidate], bytes]
    ) -> Iterator[tuple[bytes, list[_Candidate]]]:
        """Group files by a hash, and keep only groups with several files."""
        groups: dict[bytes, list[_Candidate]] = {}
        for file in files:
            try:
                groups.setdefault(key(file), []).append(file)
            except _NotOnDisk as reason:
                result.not_read[reason.state].add(1, file.size, file.allocated)
            except _Skipped as reason:
                result.skipped_count += 1
                if len(result.skipped) < top:
                    result.skipped.append(SkippedFile(file.shown, str(reason)))
        result.recall_suspected = reader.recall_suspected
        return ((digest, group) for digest, group in groups.items() if len(group) > 1)

    def readable(file: _Candidate) -> bytes:
        reader.check(file)
        return b""

    groups: list[DuplicateGroup] = []
    for size, candidates in _candidates(view, min_size):
        # First without opening anything: often too few files are left to compare.
        files = [file for _, found in split(candidates, readable) for file in found]
        result.files_compared += len(files)
        for _, similar in split(files, reader.edges):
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
                sha256 = None if view.anonymous else digest.hex()
                groups.append(DuplicateGroup(sha256, size, shown, extra))
    groups.sort(key=lambda g: (-view.rank(g.extra), g.paths))
    result.group_count = len(groups)
    result.groups = groups[:top]
    result.bytes_read = reader.bytes_read
    return result


def _candidates(view: View, min_size: int) -> Iterator[tuple[int, list[_Candidate]]]:
    """Yield distinct files that share their size, largest sizes first."""
    where = "kind = 'file' AND size >= :minimum"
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
