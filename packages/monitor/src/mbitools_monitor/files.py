"""Read the files of workflow engines without surprises."""

import os
import stat
from collections.abc import Iterator
from pathlib import Path

MAX_BYTES = 200 * 1024**2


class NotReadable(Exception):
    """A file was left out on purpose, or could not be read."""


class NotOwn(NotReadable):
    """The file belongs to somebody else, so it is none of our business."""


def own_lines(path: Path, uid: int, limit: int = MAX_BYTES) -> Iterator[str]:
    """Read the lines of a regular file that belongs to the current user."""
    try:
        # Do not wait for a pipe, and check the file that was really opened.
        descriptor = os.open(path, os.O_RDONLY | os.O_NONBLOCK | os.O_CLOEXEC)
    except OSError as error:
        raise NotReadable(error.strerror or "cannot be read") from None
    with os.fdopen(descriptor, "rb") as file:
        info = os.fstat(descriptor)
        if not stat.S_ISREG(info.st_mode):
            raise NotReadable("not a regular file")
        if info.st_uid != uid:
            raise NotOwn("belongs to another user")
        if info.st_size > limit:
            raise NotReadable(f"larger than {limit // 1024**2} MiB")
        read = 0
        try:
            while line := file.readline(1024**2):
                read += len(line)
                if read > limit:  # It is still growing.
                    return
                yield line.decode(errors="replace").rstrip("\r\n")
        except OSError as error:
            raise NotReadable(error.strerror or "cannot be read") from None
