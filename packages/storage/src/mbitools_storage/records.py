"""Metadata records exchanged between a source and the snapshot writer.

Any iterable of :class:`Batch` is a valid source. The scanner is the generic one.
A filesystem-specific source must follow the contract in ``docs/adr/0005``.
"""

from dataclasses import dataclass, field
from typing import Literal, NamedTuple

FileKind = Literal["file", "symlink", "other"]
OmissionReason = Literal["error", "boundary", "excluded"]

ROOT_ID = 1


class DirectoryRecord(NamedTuple):
    """A directory. Its ``id`` is greater than its parent's ``id``."""

    id: int
    parent_id: int | None
    name: bytes  # The root's name is its absolute path.
    allocated: int
    mtime_ns: int
    uid: int
    gid: int


class FileRecord(NamedTuple):
    """Any entry that is not a directory. Sizes are in bytes."""

    directory_id: int
    name: bytes
    kind: FileKind
    size: int
    allocated: int
    mtime_ns: int
    uid: int
    gid: int
    device: int
    inode: int
    nlink: int


class Omission(NamedTuple):
    """Something that the totals do not include.

    ``name`` is None when the omission concerns the directory itself.
    """

    directory_id: int
    name: bytes | None
    reason: OmissionReason
    detail: str


@dataclass(slots=True)
class Batch:
    """A group of records that may arrive in any order."""

    directories: list[DirectoryRecord] = field(default_factory=list)
    files: list[FileRecord] = field(default_factory=list)
    omissions: list[Omission] = field(default_factory=list)

    def __len__(self) -> int:
        return len(self.directories) + len(self.files) + len(self.omissions)
