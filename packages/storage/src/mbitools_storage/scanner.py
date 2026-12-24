"""Generic scanner that uses only standard Linux file operations."""

import errno
import fnmatch
import os
import queue
import stat
import threading
import time
from collections.abc import Iterator, Sequence
from typing import NamedTuple

from mbitools_storage.filesystem import Filesystem, open_keeping_atime
from mbitools_storage.records import (
    ROOT_ID,
    Batch,
    DirectoryRecord,
    FileKind,
    FileRecord,
    Omission,
)

_BATCH_SIZE = 2000
_MAX_DELAY = 1.0  # Seconds before a small batch is sent anyway.
_STAT_BLOCK = 512  # Unit of st_blocks on Linux, whatever the filesystem block size.
_OPEN_DIRECTORY = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC


class _Task(NamedTuple):
    id: int
    path: bytes
    uid: int


class _Stopped(Exception):
    """The consumer no longer needs records."""


class _Failure(NamedTuple):
    error: BaseException


class _RateLimiter:
    """Spread metadata operations from all threads evenly over time."""

    def __init__(self, per_second: float, stop: threading.Event) -> None:
        self._interval = 1 / per_second
        self._stop = stop
        self._lock = threading.Lock()
        self._next = time.monotonic()

    def wait(self) -> None:
        with self._lock:
            now = time.monotonic()
            slot = max(now, self._next)
            self._next = slot + self._interval
        # Very short sleeps are inaccurate, and later slots make up for them.
        if slot - now > 0.001 and self._stop.wait(slot - now):
            raise _Stopped


class _Frontier:
    """Directories still to be read, shared by all threads."""

    def __init__(self) -> None:
        self._tasks: list[_Task] = []
        self._unfinished = 0
        self._closed = False
        self._changed = threading.Condition()

    def add(self, tasks: Sequence[_Task]) -> None:
        with self._changed:
            self._tasks.extend(tasks)
            self._unfinished += len(tasks)
            self._changed.notify(len(tasks))

    def take(self, *, wait: bool) -> _Task | None:
        """Return a directory, or None when no work is left or ready."""
        with self._changed:
            while wait and not self._tasks and self._unfinished and not self._closed:
                self._changed.wait()
            if self._closed or not self._tasks:
                return None
            # The newest directory first, which keeps this list short.
            return self._tasks.pop()

    def finish(self) -> None:
        with self._changed:
            self._unfinished -= 1
            if not self._unfinished:
                self._changed.notify_all()

    def close(self) -> None:
        with self._changed:
            self._closed = True
            self._changed.notify_all()


class Scanner:
    """Read the metadata of one directory tree.

    It never follows symlinks, reads file contents or leaves the root's filesystem.
    """

    def __init__(
        self,
        root: bytes,
        filesystem: Filesystem,
        *,
        threads: int = 4,
        max_rate: float | None = None,
        exclude: Sequence[str] = (),
    ) -> None:
        self._root = root
        self._nested_mounts = filesystem.nested_mounts
        self._threads = threads
        self._exclude = [os.fsencode(pattern) for pattern in exclude]
        self._effective_uid = os.geteuid()
        self._root_device = 0
        self._last_id = ROOT_ID
        self._id_lock = threading.Lock()
        self._stop = threading.Event()
        self._limiter = _RateLimiter(max_rate, self._stop) if max_rate else None
        self._frontier = _Frontier()
        self._output: queue.Queue[Batch | _Failure | None] = queue.Queue(threads * 4)

    def __iter__(self) -> Iterator[Batch]:
        """Yield every record once. A scanner can be iterated only once."""
        info = os.lstat(self._root)
        if not stat.S_ISDIR(info.st_mode):
            raise NotADirectoryError(errno.ENOTDIR, os.strerror(errno.ENOTDIR))
        self._root_device = info.st_dev
        root = _directory_record(ROOT_ID, None, self._root, info)
        yield Batch(directories=[root])

        self._frontier.add([_Task(ROOT_ID, self._root, info.st_uid)])
        # Daemon threads, because a call to an unresponsive server cannot be stopped.
        for _ in range(self._threads):
            threading.Thread(target=self._work, daemon=True).start()
        running = self._threads
        try:
            while running:
                item = self._output.get()
                if item is None:
                    running -= 1
                elif isinstance(item, _Failure):
                    raise item.error
                else:
                    yield item
        finally:
            self._stop.set()
            self._frontier.close()

    def _work(self) -> None:
        try:
            # Handing over a batch switches threads, which costs more than reading a
            # small directory. So one batch covers several directories, but it is
            # never held back while this thread waits or for long.
            batch = Batch()
            emitted = time.monotonic()
            while True:
                task = self._frontier.take(wait=not batch)
                if task is not None:
                    try:
                        batch = self._read_directory(task, batch)
                    finally:
                        self._frontier.finish()
                    if time.monotonic() - emitted < _MAX_DELAY:
                        continue
                elif not batch:
                    break
                if batch:
                    self._emit(batch)
                    batch = Batch()
                emitted = time.monotonic()
            self._emit(None)
        except _Stopped:
            pass
        except BaseException as error:
            try:
                self._emit(_Failure(error))
            except _Stopped:
                pass

    def _emit(self, item: Batch | _Failure | None) -> None:
        while not self._stop.is_set():
            try:
                self._output.put(item, timeout=0.2)
                return
            except queue.Full:
                continue
        raise _Stopped

    def _throttle(self) -> None:
        if self._limiter:
            self._limiter.wait()

    def _new_id(self) -> int:
        with self._id_lock:
            self._last_id += 1
            return self._last_id

    def _open(self, task: _Task) -> int:
        if self._effective_uid in (0, task.uid):
            return open_keeping_atime(task.path, _OPEN_DIRECTORY)
        return os.open(task.path, _OPEN_DIRECTORY)

    def _read_directory(self, task: _Task, batch: Batch) -> Batch:
        """Add the records of a directory to ``batch`` and return what is not sent."""
        children: list[_Task] = []
        try:
            self._throttle()
            descriptor = self._open(task)
            try:
                # Opening a directory can trigger an automount.
                if os.fstat(descriptor).st_dev != self._root_device:
                    batch.omissions.append(
                        Omission(task.id, None, "boundary", "other filesystem")
                    )
                else:
                    batch = self._read_entries(task, descriptor, batch, children)
            finally:
                os.close(descriptor)
        except OSError as error:
            batch.omissions.append(_error(task.id, None, error))
        self._frontier.add(children)
        return batch

    def _read_entries(
        self, task: _Task, descriptor: int, batch: Batch, children: list[_Task]
    ) -> Batch:
        subdirectories: set[bytes] = set()
        try:
            with os.scandir(descriptor) as entries:
                for entry in entries:
                    name = os.fsencode(entry.name)
                    if self._is_excluded(name):
                        batch.omissions.append(
                            Omission(task.id, name, "excluded", "matches --exclude")
                        )
                        continue
                    self._throttle()
                    try:
                        info = entry.stat(follow_symlinks=False)
                    except OSError as error:
                        batch.omissions.append(_error(task.id, name, error))
                        continue
                    if not stat.S_ISDIR(info.st_mode):
                        batch.files.append(_file_record(task.id, name, info))
                    elif name not in subdirectories:
                        # A listing can repeat a name if the directory is changing.
                        subdirectories.add(name)
                        path = os.path.join(task.path, name)
                        if boundary := self._boundary(path, info):
                            batch.omissions.append(
                                Omission(task.id, name, "boundary", boundary)
                            )
                        else:
                            child = self._new_id()
                            batch.directories.append(
                                _directory_record(child, task.id, name, info)
                            )
                            children.append(_Task(child, path, info.st_uid))
                    if len(batch) >= _BATCH_SIZE:
                        self._emit(batch)
                        batch = Batch()
        except OSError as error:
            # Reading stopped part-way. Keep what was already found.
            batch.omissions.append(_error(task.id, None, error))
        return batch

    def _is_excluded(self, name: bytes) -> bool:
        return any(fnmatch.fnmatchcase(name, pattern) for pattern in self._exclude)

    def _boundary(self, path: bytes, info: os.stat_result) -> str | None:
        if info.st_dev != self._root_device:
            return "other filesystem"
        # A bind mount can expose the same device a second time.
        if path in self._nested_mounts:
            return "mount point"
        return None


def _error(directory_id: int, name: bytes | None, error: OSError) -> Omission:
    code = errno.errorcode.get(error.errno or 0, "UNKNOWN")
    return Omission(directory_id, name, "error", code)


def _directory_record(
    id: int, parent_id: int | None, name: bytes, info: os.stat_result
) -> DirectoryRecord:
    return DirectoryRecord(
        id,
        parent_id,
        name,
        info.st_blocks * _STAT_BLOCK,
        info.st_mtime_ns,
        info.st_uid,
        info.st_gid,
    )


def _file_record(directory_id: int, name: bytes, info: os.stat_result) -> FileRecord:
    kind: FileKind = "other"
    if stat.S_ISREG(info.st_mode):
        kind = "file"
    elif stat.S_ISLNK(info.st_mode):
        kind = "symlink"
    return FileRecord(
        directory_id,
        name,
        kind,
        info.st_size,
        info.st_blocks * _STAT_BLOCK,
        info.st_mtime_ns,
        info.st_uid,
        info.st_gid,
        info.st_dev,
        info.st_ino,
        info.st_nlink,
    )
