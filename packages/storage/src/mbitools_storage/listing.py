"""Read metadata from a list made by GNU find, instead of scanning.

This is a second source of records, following the contract in ``docs/adr/0005``.
"""

import re
from collections.abc import Iterator
from typing import BinaryIO

from mbitools_storage.records import (
    ROOT_ID,
    Batch,
    DirectoryRecord,
    FileKind,
    FileRecord,
    Omission,
)

# type, size, 512-byte blocks, mtime, uid, gid, device, inode, links, user, path
FIND_FORMAT = r"%y %s %b %T@ %U %G %D %i %n %u %p\0"

_RECORD = re.compile(
    rb"(\S) (\d+) (\d+) (-?\d+)(?:\.(\d+))? (\d+) (\d+) "
    rb"(\d+) (\d+) (\d+) ([^/]*) (/.*)",
    re.DOTALL,
)
_KINDS: dict[bytes, FileKind] = {b"f": "file", b"l": "symlink"}
_BATCH_SIZE = 2000
_READ_SIZE = 1024**2
_MAX_RECORD = 1024**2


class ListingError(Exception):
    """The list does not have the expected format."""


class Listing:
    """Convert a list to records. ``root`` is known once iteration has started."""

    def __init__(self, stream: BinaryIO) -> None:
        self._stream = stream
        self._directories: dict[bytes, int] = {}
        self._outside: set[bytes] = set()
        self._device = 0
        self.root = b""
        # Names come from the machine that made the list. Here, the same identifiers
        # may belong to other people.
        self.owners: dict[int, str] = {}

    def __iter__(self) -> Iterator[Batch]:
        batch = Batch()
        for number, record in enumerate(self._records(), 1):
            try:
                self._add(batch, record)
            except ValueError as error:
                raise ListingError(f"record {number}: {error}") from None
            if len(batch) >= _BATCH_SIZE:
                yield batch
                batch = Batch()
        if not self._directories:
            raise ListingError("the list is empty")
        yield batch

    def _records(self) -> Iterator[bytes]:
        rest = b""
        while data := self._stream.read(_READ_SIZE):
            *records, rest = (rest + data).split(b"\0")
            yield from records
            if len(rest) > _MAX_RECORD:
                raise ListingError("a record is too long: end each with a NUL byte")
        if rest:
            raise ListingError("the list is cut off: it does not end with a NUL byte")

    def _add(self, batch: Batch, record: bytes) -> None:
        match = _RECORD.fullmatch(record)
        if not match:
            raise ValueError("unexpected format")
        kind, *_, user, path = match.groups()
        seconds, fraction = int(match[4]), match[5] or b""
        nanoseconds = int(fraction[:9].ljust(9, b"0"))
        sign = -1 if match[4].startswith(b"-") else 1
        mtime_ns = seconds * 10**9 + sign * nanoseconds
        size, blocks = int(match[2]), int(match[3])
        uid, gid, device, inode, nlink = (int(match[i]) for i in range(6, 11))
        if (
            max(size, blocks * 512, uid, gid, nlink) >= 2**63
            or max(device, inode) >= 2**64
        ):
            raise ValueError("a number is too large")
        if uid not in self.owners and user != match[6]:  # find falls back to the ID.
            self.owners[uid] = user.decode("utf-8", "replace")

        if not self._directories:
            if kind != b"d":
                raise ValueError("the first item must be the listed directory")
            self.root = path.rstrip(b"/") or b"/"
            self._directories[self.root] = ROOT_ID
            self._device = device
            batch.directories.append(
                DirectoryRecord(
                    ROOT_ID, None, self.root, blocks * 512, mtime_ns, uid, gid
                )
            )
            return
        parent_path, _, name = path.rpartition(b"/")
        if parent_path in self._outside:
            if kind == b"d":
                self._outside.add(path)
            return
        parent = self._directories.get(parent_path or b"/")
        if parent is None or not name:
            raise ValueError("an item comes before its directory, or has another root")
        if kind == b"d":
            if path in self._directories:
                raise ValueError("a directory is listed twice")
            if device != self._device:
                # The scanner does not enter other filesystems either.
                self._outside.add(path)
                batch.omissions.append(
                    Omission(parent, name, "boundary", "other filesystem")
                )
                return
            id = len(self._directories) + 1
            self._directories[path] = id
            batch.directories.append(
                DirectoryRecord(id, parent, name, blocks * 512, mtime_ns, uid, gid)
            )
        else:
            batch.files.append(
                FileRecord(
                    parent,
                    name,
                    _KINDS.get(kind, "other"),
                    size,
                    blocks * 512,
                    mtime_ns,
                    uid,
                    gid,
                    device,
                    inode,
                    nlink,
                )
            )
