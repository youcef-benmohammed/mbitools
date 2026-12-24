"""Generic filesystem facts, detected without assuming a filesystem type."""

import errno
import os
import re
from dataclasses import dataclass
from pathlib import Path

_MOUNTINFO = Path("/proc/self/mountinfo")
_OCTAL_ESCAPE = re.compile(rb"\\([0-7]{3})")


@dataclass(frozen=True, slots=True)
class Mount:
    """One line of the Linux mount table."""

    mount_point: bytes
    type: str
    options: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class Filesystem:
    """What is known about the filesystem that holds the scan root.

    ``type`` and ``options`` are reported as facts. Scanning does not depend on them.
    """

    type: str | None
    options: tuple[str, ...]
    nested_mounts: frozenset[bytes]


def parse_mountinfo(data: bytes) -> list[Mount]:
    """Parse ``/proc/self/mountinfo``, ignoring malformed lines."""
    mounts = []
    for line in data.splitlines():
        before, separator, after = line.partition(b" - ")
        fields, source = before.split(b" "), after.split(b" ")
        if not separator or len(fields) < 6:
            continue
        mount_point = _OCTAL_ESCAPE.sub(
            lambda match: bytes([int(match[1], 8) & 0xFF]), fields[4]
        )
        options = tuple(os.fsdecode(fields[5]).split(","))
        mounts.append(Mount(mount_point, os.fsdecode(source[0]), options))
    return mounts


def _contains(parent: bytes, child: bytes) -> bool:
    return child == parent or child.startswith(parent.rstrip(b"/") + b"/")


def describe(root: bytes, mounts: list[Mount]) -> Filesystem:
    """Describe the filesystem at ``root``, an absolute path without symlinks."""
    holder: Mount | None = None
    for mount in mounts:
        # Later mounts hide earlier ones at the same mount point.
        if _contains(mount.mount_point, root) and (
            holder is None or len(mount.mount_point) >= len(holder.mount_point)
        ):
            holder = mount
    nested = frozenset(
        mount.mount_point
        for mount in mounts
        if mount.mount_point != root and _contains(root, mount.mount_point)
    )
    if holder is None:
        return Filesystem(None, (), nested)
    return Filesystem(holder.type, holder.options, nested)


def detect(root: bytes) -> Filesystem:
    """Describe the filesystem at ``root``. Unavailable facts are left unknown."""
    try:
        data = _MOUNTINFO.read_bytes()
    except OSError:
        data = b""
    return describe(root, parse_mountinfo(data))


def open_keeping_atime(path: bytes, flags: int) -> int:
    """Open without updating the access time, or normally if that is not possible.

    Only the owner or root may ask for this, and some filesystems refuse it.
    """
    try:
        return os.open(path, flags | os.O_NOATIME)
    except OSError as error:
        if error.errno not in (errno.EPERM, errno.EINVAL, errno.EOPNOTSUPP):
            raise
    return os.open(path, flags)
