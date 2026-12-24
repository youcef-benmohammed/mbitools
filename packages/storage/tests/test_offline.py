"""Simulate storage that keeps file contents on tape. No real HSM is used here."""

import errno
import json
import os
import sqlite3
import struct
from collections.abc import Callable
from contextlib import closing
from pathlib import Path
from types import SimpleNamespace
from typing import Any, cast

import pytest

from mbitools_storage.cli import main
from mbitools_storage.residency import by_space, lustre_released, residency

SIZE = 300_000
RELEASED = 0x80000001
PLAIN = 0x0BD10BD0


def plain(pattern: int = 1, magic: int = PLAIN) -> bytes:
    return struct.pack("=II16xIHH", magic, pattern, 1 << 20, 1, 0)


def composite(*patterns: int) -> bytes:
    """Build a Lustre progressive file layout, as described in lustre_user.h."""
    header, entry = 32, 48
    blobs = [plain(pattern) for pattern in patterns]
    offset = header + entry * len(blobs)
    entries = b""
    for number, blob in enumerate(blobs):
        entries += struct.pack(
            "=IIQQIIIQBBH", number, 0, 0, 0, offset, len(blob), 0, 0, 0, 0, 0
        )
        offset += len(blob)
    start = struct.pack("=IIIHHHBBHHQ", 0x0BD60BD0, offset, 0, 0, len(blobs), *[0] * 6)
    assert (len(start), len(entries)) == (header, entry * len(blobs))
    return start + entries + b"".join(blobs)


class Storage:
    """A tree of files, with a record of every path that is opened."""

    def __init__(self, tmp_path: Path) -> None:
        self.root = tmp_path / "data"
        self.root.mkdir()
        self.snapshot = tmp_path / "s"
        self.opened: list[str] = []
        self.layouts: dict[str, bytes | int] = {}

    def full(self, *names: str) -> None:
        for name in names:
            (self.root / name).write_bytes(b"x" * SIZE)

    def sparse(self, *names: str, stored: int = 0) -> None:
        for name in names:
            with (self.root / name).open("wb") as file:
                file.write(b"x" * stored)
                file.truncate(SIZE)

    def scan(self) -> None:
        assert main(["scan", str(self.root), "-o", str(self.snapshot)]) == 0

    def record_one_block(self) -> None:
        """Describe every file as Lustre describes a released file."""
        with closing(sqlite3.connect(self.snapshot)) as db:
            db.execute("UPDATE files SET allocated = 512")
            db.commit()

    def duplicates(self, *options: str) -> int:
        self.opened.clear()
        command = ["duplicates", str(self.snapshot), "--min-size", "1", *options]
        return main(command)


@pytest.fixture
def storage(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Storage:
    made = Storage(tmp_path)
    real_open = os.open

    def recording_open(path: Any, *arguments: Any, **options: Any) -> int:
        name = os.fsdecode(path)
        if name.startswith(str(made.root) + "/"):
            made.opened.append(Path(name).name)
        return real_open(path, *arguments, **options)

    def getxattr(target: Any, name: str, *, follow_symlinks: bool = True) -> bytes:
        assert name == "lustre.lov"
        if isinstance(target, int):
            target = os.readlink(f"/proc/self/fd/{target}")
        layout = made.layouts.get(Path(os.fsdecode(target)).name, errno.EOPNOTSUPP)
        if isinstance(layout, int):
            raise OSError(layout, os.strerror(layout))
        return layout

    monkeypatch.setattr(os, "open", recording_open)
    monkeypatch.setattr(os, "getxattr", getxattr)
    return made


Capture = pytest.CaptureFixture[str]


@pytest.mark.parametrize(
    ("size", "allocated", "expected"),
    [
        (0, 0, "on-disk"),
        (100, 512, "on-disk"),
        (SIZE, SIZE + 4096, "on-disk"),
        (SIZE, 0, "offline"),
        (SIZE, 512, "offline"),  # Lustre reports one block for released files.
        (SIZE, 4096, "partial"),
        (SIZE, SIZE - 1, "partial"),
    ],
)
def test_space_that_is_used(size: int, allocated: int, expected: str) -> None:
    assert by_space(size, allocated) == expected


@pytest.mark.parametrize(
    ("layout", "expected"),
    [
        (plain(), False),
        (plain(RELEASED), True),
        (plain(RELEASED, 0x0BD30BD0), True),
        (composite(1, 1), False),
        (composite(1, RELEASED), True),
        (composite(), None),
        (plain(magic=0x0BD70BD0), None),  # A layout kept by another system.
        (composite(1, 1)[:60], None),
        (b"", None),
    ],
)
def test_lustre_layouts(layout: bytes, expected: bool | None) -> None:
    assert lustre_released(layout) is expected


@pytest.mark.parametrize(
    ("layout", "blocks", "expected"),
    [
        (errno.EOPNOTSUPP, 1000, "on-disk"),
        (errno.ENODATA, 8, "partial"),
        (errno.EIO, 1000, "partial"),  # The state is unknown, so not trusted.
        (errno.EACCES, 1, "offline"),
        (plain(), 1000, "on-disk"),
        (plain(), 8, "on-disk"),  # Sparse or compressed.
        (plain(), 1, "offline"),  # An outdated layout, or a contradiction.
        (plain(RELEASED), 1000, "offline"),
        (b"unknown layout", 1000, "partial"),
    ],
)
def test_doubt_counts_against_reading(
    storage: Storage, layout: bytes | int, blocks: int, expected: str
) -> None:
    storage.layouts["a"] = layout
    info = cast(os.stat_result, SimpleNamespace(st_size=SIZE, st_blocks=blocks))
    assert residency(bytes(storage.root / "a"), info) == expected


def test_released_lustre_files_are_never_opened(
    storage: Storage, capsys: Capture
) -> None:
    storage.full("a", "b", "c")
    storage.layouts = {"a": plain(RELEASED), "b": composite(1, RELEASED), "c": plain()}
    storage.scan()
    assert storage.duplicates() == 0
    assert storage.opened == []
    output = capsys.readouterr().out
    assert "2 files (585.9 KiB) that may be offline" in output
    assert "Other systems can hide them" in output


def test_one_block_in_the_snapshot_is_enough_to_refuse(storage: Storage) -> None:
    storage.full("a", "b")
    storage.scan()
    storage.record_one_block()
    assert storage.duplicates() == 0
    assert storage.opened == []


def test_stubs_and_empty_files_need_different_permission(
    storage: Storage, capsys: Capture
) -> None:
    storage.sparse("a", "b")
    storage.sparse("stub1", "stub2", stored=4096)
    storage.full("full1", "full2")
    storage.scan()
    full, stubs = {"full1", "full2"}, {"stub1", "stub2"}
    for options, expected in (
        ([], full),
        (["--include-partial"], full | stubs),
        (["--include-offline"], full | stubs | {"a", "b"}),
    ):
        capsys.readouterr()
        assert storage.duplicates(*options) == 0
        assert set(storage.opened) == expected
        output = capsys.readouterr().out
        assert ("may be offline, for" in output) == ("a" not in expected)
        assert ("less space than their size" in output) == ("stub1" not in expected)


def test_files_that_move_to_tape_after_the_scan(storage: Storage) -> None:
    storage.full("a", "b")
    storage.scan()
    for name in ("a", "b"):
        time_ns = (storage.root / name).stat().st_mtime_ns
        os.truncate(storage.root / name, 0)
        os.truncate(storage.root / name, SIZE)
        os.utime(storage.root / name, ns=(time_ns, time_ns))
    assert storage.duplicates() == 0
    assert storage.opened == []


def test_files_that_move_to_tape_while_reading(
    storage: Storage, monkeypatch: pytest.MonkeyPatch
) -> None:
    storage.full("a", "b")
    storage.scan()
    real = os.pread
    reads = 0

    def release(descriptor: int, amount: int, offset: int) -> bytes:
        nonlocal reads
        reads += 1
        storage.layouts = {"a": plain(RELEASED), "b": plain(RELEASED)}
        return real(descriptor, amount, offset)

    monkeypatch.setattr(os, "pread", release)
    assert storage.duplicates() == 0
    # Only the file that was already open is read, and only its two ends.
    assert (storage.opened, reads) == (["a"], 2)


def recalling() -> Callable[[int, int, int], bytes]:
    """Return a read function that first fills the file, as a recall does."""
    real = os.pread

    def read(descriptor: int, amount: int, offset: int) -> bytes:
        name = os.readlink(f"/proc/self/fd/{descriptor}")
        time_ns = os.stat(name).st_mtime_ns
        with Path(name).open("r+b") as file:
            os.posix_fallocate(file.fileno(), 0, SIZE)
        os.utime(name, ns=(time_ns, time_ns))
        return real(descriptor, amount, offset)

    return read


@pytest.mark.parametrize("option", ["--include-partial", "--include-offline"])
def test_a_recall_stops_reading_unless_it_was_accepted(
    storage: Storage, monkeypatch: pytest.MonkeyPatch, capsys: Capture, option: str
) -> None:
    names = [f"stub{number}" for number in range(6)]
    storage.sparse(*names, stored=4096)
    storage.scan()
    monkeypatch.setattr(os, "pread", recalling())
    capsys.readouterr()
    status = storage.duplicates(option)
    output = capsys.readouterr().out
    if option == "--include-partial":
        assert status == 3
        # The simulation opens files too, through Path, which os.open does not see.
        assert set(storage.opened) == {"stub0"}
        assert "WARNING: A file gained space" in output
    else:
        assert status == 0
        assert set(storage.opened) == set(names)


def test_json_reports_what_was_left_out(storage: Storage, capsys: Capture) -> None:
    storage.sparse("a", "b")
    storage.scan()
    capsys.readouterr()
    assert storage.duplicates("--format", "json") == 0
    result = json.loads(capsys.readouterr().out)
    assert result["not_read"]["maybe_offline"]["files"] == 2
    assert result["not_read"]["partly_stored"]["files"] == 0
    assert result["recall_suspected"] is False
    assert "Other systems" in result["detection_limits"]


@pytest.mark.parametrize("command", ["scan", "summary", "findings", "report"])
def test_other_commands_never_open_files(storage: Storage, command: str) -> None:
    storage.full("a", "b")
    storage.sparse("c")
    storage.scan()
    storage.opened.clear()
    output = str(storage.snapshot) + command
    if command == "scan":
        assert main(["scan", str(storage.root), "-o", output]) == 0
    else:
        options = ["-o", output] if command == "report" else []
        assert main([command, str(storage.snapshot), *options]) == 0
    assert storage.opened == []


def test_a_file_that_becomes_stale_is_skipped(
    storage: Storage, monkeypatch: pytest.MonkeyPatch, capsys: Capture
) -> None:
    storage.full("a", "b", "c")
    storage.scan()
    real = os.fstat

    def fstat(descriptor: int) -> os.stat_result:
        if os.readlink(f"/proc/self/fd/{descriptor}").endswith("/a"):
            raise OSError(errno.ESTALE, os.strerror(errno.ESTALE))
        return real(descriptor)

    monkeypatch.setattr(os, "fstat", fstat)
    capsys.readouterr()
    assert storage.duplicates() == 3
    output = capsys.readouterr().out
    assert "a: Stale file handle" in output
    assert "2 files of 293.0 KiB" in output
