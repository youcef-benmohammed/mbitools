import errno
import os
import subprocess
import threading
import time
from collections.abc import Callable, Iterator
from contextlib import closing
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path

import pytest
from conftest import Summarizer

from mbitools_storage.filesystem import detect
from mbitools_storage.records import Batch
from mbitools_storage.scanner import Scanner
from mbitools_storage.snapshot import open_snapshot, write_snapshot
from mbitools_storage.summary import Summary, summarize
from mbitools_storage.view import View


def du(root: Path) -> int:
    command = ["du", "-sx", "--block-size=1", str(root)]
    result = subprocess.run(command, capture_output=True, check=True)
    return int(result.stdout.split()[0])


def reasons(summary: Summary) -> list[tuple[bytes, str, str]]:
    return [(o.path, o.reason, o.detail) for o in summary.omissions]


def test_allocated_total_matches_du(tree: Path, scan: Summarizer) -> None:
    assert scan(tree).total.allocated_bytes == du(tree)


def test_every_directory_total_matches_du(tree: Path, scan: Summarizer) -> None:
    # The link in "project" represents the shared inode, so check the directories
    # where du sees the same set of files.
    (tree / "project" / "aligned.bam").unlink()
    directories = scan(tree).directories
    assert len(directories) == 6
    for item in directories:
        assert item.usage.allocated_bytes == du(Path(os.fsdecode(item.path)))


def test_counts_and_apparent_size(tree: Path, scan: Summarizer) -> None:
    summary = scan(tree)
    links = len(os.fsencode(tree)) + len("missing")
    assert summary.directory_count == 6
    assert summary.total.files == 8  # Seven single entries and one hard-linked file.
    assert summary.total.apparent_bytes == 300_000 + 5 + 50_000_000 + 200_000 + links


def test_result_does_not_depend_on_threads(tree: Path, scan: Summarizer) -> None:
    for number in range(300):
        source = tree / "project" / f"d{number % 20}"
        source.mkdir(exist_ok=True)
        (source / f"{number}").write_bytes(b"x" * number)
        target = tree / "project" / f"d{(number * 7) % 20}"
        target.mkdir(exist_ok=True)
        (target / f"link{number}").hardlink_to(source / f"{number}")
    expected = scan(tree, top=15, threads=1)
    for _ in range(5):
        assert scan(tree, top=15, threads=8) == expected


def test_large_directory_is_split_into_batches(
    tmp_path: Path, scan: Summarizer
) -> None:
    root = tmp_path / "large"
    root.mkdir()
    for number in range(4500):
        (root / str(number)).touch()
    batches = list(Scanner(bytes(root), detect(bytes(root))))
    assert max(map(len, batches)) <= 2000
    assert scan(root).total.files == 4500


def test_names_that_are_not_text(tmp_path: Path, scan: Summarizer) -> None:
    root = tmp_path / "names"
    root.mkdir()
    name = b"bad\xff\n\x1b[31m\t.bam"
    (root / os.fsdecode(name)).write_text("x")
    assert scan(root).files[0].path == bytes(root) + b"/" + name


def test_excluded_names_are_reported(tree: Path, scan: Summarizer) -> None:
    summary = scan(tree, exclude=["work", "*.gz"])
    assert summary.omission_counts == {"error": 0, "boundary": 0, "excluded": 2}
    assert summary.directory_count == 4
    assert all(b"work" not in item.path for item in summary.files)


def test_same_device_mount_is_not_entered(tree: Path, tmp_path: Path) -> None:
    # A bind mount has the same device number, so only the mount table reveals it.
    root = bytes(tree)
    filesystem = replace(detect(root), nested_mounts=frozenset({root + b"/project"}))
    omissions = [o for b in Scanner(root, filesystem) for o in b.omissions]
    assert [(o.name, o.reason, o.detail) for o in omissions] == [
        (b"project", "boundary", "mount point")
    ]


@pytest.mark.skipif(os.geteuid() == 0, reason="root can read every directory")
def test_unreadable_directory_is_reported(tree: Path, scan: Summarizer) -> None:
    closed = tree / "project" / "raw"
    closed.chmod(0)
    try:
        summary = scan(tree)
    finally:
        closed.chmod(0o700)
    assert reasons(summary) == [(bytes(closed), "error", "EACCES")]
    assert summary.total.files == 7


class FakeEntries:
    """Wrap os.scandir to simulate a changing or failing filesystem."""

    def __init__(self, entries: Iterator[os.DirEntry[str]]) -> None:
        self.entries = entries

    def __enter__(self) -> Iterator[os.DirEntry[str]]:
        return self.entries

    def __exit__(self, *_: object) -> None:
        pass


Change = Callable[[list[os.DirEntry[str]]], Iterator[os.DirEntry[str]]]


def replace_scandir(monkeypatch: pytest.MonkeyPatch, change: Change) -> None:
    original = os.scandir

    def scandir(descriptor: int) -> FakeEntries:
        with original(descriptor) as entries:
            found = list(entries)
        return FakeEntries(change(found))

    monkeypatch.setattr(os, "scandir", scandir)


def test_file_that_vanishes_is_reported(
    tree: Path, scan: Summarizer, monkeypatch: pytest.MonkeyPatch
) -> None:
    def vanish(entries: list[os.DirEntry[str]]) -> Iterator[os.DirEntry[str]]:
        for entry in entries:
            if entry.name == "notes.txt":
                (tree / "project" / "notes.txt").unlink()
            yield entry

    replace_scandir(monkeypatch, vanish)
    summary = scan(tree)
    expected = (bytes(tree / "project" / "notes.txt"), "error", "ENOENT")
    assert reasons(summary) == [expected]
    assert summary.total.files == 7


def test_repeated_names_are_counted_once(
    tree: Path, scan: Summarizer, monkeypatch: pytest.MonkeyPatch
) -> None:
    expected = scan(tree)
    replace_scandir(monkeypatch, lambda entries: iter(entries * 2))
    assert scan(tree) == expected


def test_listing_that_fails_midway_keeps_earlier_entries(
    tmp_path: Path, scan: Summarizer, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = tmp_path / "failing"
    root.mkdir()
    (root / "a").touch()
    (root / "b").touch()

    def fail(entries: list[os.DirEntry[str]]) -> Iterator[os.DirEntry[str]]:
        yield entries[0]
        raise OSError(errno.ESTALE, "stale")

    replace_scandir(monkeypatch, fail)
    summary = scan(root)
    assert reasons(summary) == [(bytes(root), "error", "ESTALE")]
    assert summary.total.files == 1


def test_directory_replaced_by_a_symlink_is_not_followed(
    tree: Path, scan: Summarizer, monkeypatch: pytest.MonkeyPatch
) -> None:
    outside = tree.parent / "outside"
    outside.mkdir()
    (outside / "secret").touch()
    original = os.open

    def swap(path: bytes, flags: int, mode: int = 0o777) -> int:
        if path == bytes(tree / "empty") and not (tree / "empty").is_symlink():
            (tree / "empty").rmdir()
            (tree / "empty").symlink_to(outside)
        return original(path, flags, mode)

    monkeypatch.setattr("mbitools_storage.scanner.os.open", swap)
    path, reason, _ = reasons(scan(tree))[0]
    assert (path, reason) == (bytes(tree / "empty"), "error")


def test_works_when_noatime_is_refused(
    tree: Path, scan: Summarizer, monkeypatch: pytest.MonkeyPatch
) -> None:
    expected = scan(tree)
    original = os.open

    def refuse(path: bytes, flags: int, mode: int = 0o777) -> int:
        if flags & os.O_NOATIME:
            raise PermissionError(errno.EPERM, "refused")
        return original(path, flags, mode)

    monkeypatch.setattr("mbitools_storage.scanner.os.open", refuse)
    assert scan(tree) == expected


def test_max_rate_limits_operations(tmp_path: Path, scan: Summarizer) -> None:
    root = tmp_path / "slow"
    root.mkdir()
    for number in range(99):
        (root / str(number)).touch()
    start = time.monotonic()
    scan(root, max_rate=200)  # 100 operations: one directory and 99 files.
    assert time.monotonic() - start >= 0.45


def test_worker_failure_stops_the_scan(
    tree: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def fail(*_: object) -> None:
        raise RuntimeError("bug")

    monkeypatch.setattr("mbitools_storage.scanner._file_record", fail)
    with pytest.raises(RuntimeError, match="bug"):
        list(Scanner(bytes(tree), detect(bytes(tree))))


def test_abandoned_scan_stops_its_threads(tree: Path) -> None:
    before = threading.active_count()
    batches: Iterator[Batch] = iter(Scanner(bytes(tree), detect(bytes(tree))))
    next(batches)
    next(batches)
    batches.close()  # type: ignore[attr-defined]
    deadline = time.monotonic() + 5
    while threading.active_count() > before and time.monotonic() < deadline:
        time.sleep(0.01)
    assert threading.active_count() == before


def test_projects_types_and_ages(tree: Path, tmp_path: Path) -> None:
    old = tree / "project" / "raw" / "reads.fastq.gz"
    os.utime(old, (0, time.time() - 400 * 86_400))
    snapshot = tmp_path / "s"
    started = datetime.now(UTC).isoformat()
    scanner = Scanner(bytes(tree), detect(bytes(tree)))
    write_snapshot(snapshot, scanner, lambda: {"started_at": started})
    with closing(open_snapshot(snapshot)) as db:
        summary = summarize(View(db))
    assert [p.path for p in summary.projects] == [
        bytes(tree / "project"),
        bytes(tree / "empty"),
    ]
    assert summary.projects[0].usage.allocated_bytes == du(tree / "project")
    assert summary.projects[1].newest_ns is None
    types = {t.label: t.usage.files for t in summary.types}
    assert types == {
        "FASTQ, compressed": 1,
        "BAM": 2,
        "Text": 1,
        "Other": 1,
        "Symlink or special file": 3,
    }
    ages = {a.label: a.usage.files for a in summary.ages}
    assert ages == {"under 30 days": 7, "1 to 2 years": 1}
    for groups in (summary.types, summary.ages):
        assert sum(g.usage.files for g in groups) == summary.total.files


def test_small_directories_share_batches(tmp_path: Path) -> None:
    # Handing over every small directory on its own made scans several times slower.
    for number in range(300):
        (tmp_path / str(number)).mkdir()
        (tmp_path / str(number) / "file").touch()
    batches = list(Scanner(bytes(tmp_path), detect(bytes(tmp_path)), threads=1))
    assert sum(len(batch.files) for batch in batches) == 300
    assert len(batches) < 20


def test_records_are_not_held_back_while_waiting(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    (tmp_path / "slow").mkdir()
    (tmp_path / "file").touch()
    release = threading.Event()
    real = os.open

    def slow(path: bytes, *arguments: int) -> int:
        if path.endswith(b"/slow"):
            release.wait(10)
        return real(path, *arguments)

    monkeypatch.setattr(os, "open", slow)
    monkeypatch.setattr("mbitools_storage.scanner._MAX_DELAY", 0.0)
    batches = iter(Scanner(bytes(tmp_path), detect(bytes(tmp_path)), threads=2))
    next(batches)  # The root itself.
    assert [file.name for file in next(batches).files] == [b"file"]
    release.set()
    assert len(list(batches)) <= 1
