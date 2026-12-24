"""Decide whether a file is on disk before reading it.

Hierarchical storage management (HSM) moves file contents to tape or other slow
storage and keeps the name and size. Reading such a file recalls it, which can take
hours, fill the filesystem and occupy tape drives that others need. No standard
Linux call tells whether that would happen, so doubt always counts against reading.
"""

import errno
import os
import struct
from typing import Literal

Residency = Literal["on-disk", "partial", "offline"]

_BLOCK = 512
_LUSTRE_LAYOUT = "lustre.lov"
# From lustre_user.h. Layouts use the byte order of the host.
_RELEASED = 0x80000000
_PLAIN_LAYOUTS = (0x0BD10BD0, 0x0BD30BD0, 0x0BD50BD0)
_COMPOSITE_LAYOUT = 0x0BD60BD0
_COMPOSITE_HEADER = struct.Struct("=IIIHH16x")
_COMPOSITE_ENTRY = struct.Struct("=24xI20x")
_PATTERN = struct.Struct("=II")


def by_space(size: int, allocated: int) -> Residency:
    """Judge a file by the space it uses, which any filesystem may report.

    One block counts as none, because Lustre reports one for released files.
    A partly stored file can be a stub, but also a sparse or compressed file.
    """
    if allocated >= size:
        return "on-disk"
    return "offline" if allocated <= _BLOCK else "partial"


def lustre_released(layout: bytes) -> bool | None:
    """Return whether a Lustre layout is released, or None if it is not understood."""
    try:
        magic, pattern = _PATTERN.unpack_from(layout)
        if magic in _PLAIN_LAYOUTS:
            return bool(pattern & _RELEASED)
        if magic != _COMPOSITE_LAYOUT:
            return None
        *_, count = _COMPOSITE_HEADER.unpack_from(layout)
        released = False
        for index in range(count):
            position = _COMPOSITE_HEADER.size + index * _COMPOSITE_ENTRY.size
            (offset,) = _COMPOSITE_ENTRY.unpack_from(layout, position)
            magic, pattern = _PATTERN.unpack_from(layout, offset)
            if magic not in _PLAIN_LAYOUTS:
                return None
            released |= bool(pattern & _RELEASED)
        return released if count else None
    except struct.error:
        return None


def residency(target: bytes | int, info: os.stat_result) -> Residency:
    """Judge a file, given by path or descriptor, without reading its contents."""
    space = by_space(info.st_size, info.st_blocks * _BLOCK)
    try:
        if isinstance(target, int):
            layout = os.getxattr(target, _LUSTRE_LAYOUT)
        else:
            layout = os.getxattr(target, _LUSTRE_LAYOUT, follow_symlinks=False)
    except OSError as error:
        if error.errno in (errno.ENODATA, errno.EOPNOTSUPP):
            return space  # Not Lustre, or no layout.
        return "partial" if space == "on-disk" else space
    released = lustre_released(layout)
    if released or space == "offline":
        return "offline"
    if released is None:
        return "partial"
    return "on-disk"  # Lustre keeps files whole, so this one is sparse or compressed.
