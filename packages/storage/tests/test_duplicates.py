import os
import time
from collections.abc import Callable
from contextlib import closing
from pathlib import Path

import pytest

from mbitools_storage.duplicates import Duplicates, find_duplicates
from mbitools_storage.filesystem import detect
from mbitools_storage.output import duplicates_json, duplicates_text, duplicates_tsv
from mbitools_storage.scanner import Scanner
from mbitools_storage.snapshot import open_snapshot, write_snapshot
from mbitools_storage.view import View

SIZE = 300_000


@pytest.fixture
def root(tmp_path: Path) -> Path:
    path = tmp_path / "data"
    path.mkdir()
    return path


def duplicates(
    root: Path,
    change: Callable[[], object] = lambda: None,
    *,
    top: int = 20,
    min_size: int = 1,
    rate: int | None = None,
    anonymous: bool = False,
) -> Duplicates:
    """Scan, apply a change, then look for duplicates."""
    snapshot = root.parent / "snapshot"
    snapshot.unlink(missing_ok=True)
    write_snapshot(snapshot, Scanner(bytes(root), detect(bytes(root))), dict)
    change()
    with closing(open_snapshot(snapshot)) as db:
        return find_duplicates(
            View(db, anonymous=anonymous),
            top=top,
            min_size=min_size,
            max_bytes_per_second=rate,
        )


def test_finds_identical_contents_whatever_the_name(root: Path) -> None:
    data = os.urandom(SIZE)
    for name in ("b.bam", "a.bam", "c.txt"):
        (root / name).write_bytes(data)
    (root / "other.bam").write_bytes(os.urandom(SIZE))
    result = duplicates(root)
    assert result.group_count == 1
    group = result.groups[0]
    assert group.paths == [bytes(root / n) for n in ("a.bam", "b.bam", "c.txt")]
    assert (group.extra.files, group.extra.apparent_bytes) == (2, 2 * SIZE)
    assert result.files_compared == 4


def test_difference_in_the_middle_is_found(root: Path) -> None:
    data = bytearray(os.urandom(SIZE))
    (root / "a").write_bytes(data)
    data[SIZE // 2] ^= 1
    (root / "b").write_bytes(data)
    assert duplicates(root).group_count == 0


def test_files_with_different_sizes_are_not_read(root: Path) -> None:
    (root / "a").write_bytes(b"x" * SIZE)
    (root / "b").write_bytes(b"x" * (SIZE + 1))
    assert duplicates(root).bytes_read == 0


def test_hard_links_are_not_duplicates(root: Path) -> None:
    (root / "a").write_bytes(os.urandom(SIZE))
    (root / "b").hardlink_to(root / "a")
    assert duplicates(root).files_compared == 0


def test_small_files_overlap_at_the_edges(root: Path) -> None:
    for name in ("a", "b"):
        (root / name).write_bytes(b"tiny")
    assert duplicates(root).group_count == 1
    assert duplicates(root, min_size=5).group_count == 0


@pytest.mark.parametrize("others", [True, False])
def test_files_without_allocated_space_are_never_read(root: Path, others: bool) -> None:
    # Files moved to tape look like this, and reading them would recall them.
    for name in ("a", "b"):
        with (root / name).open("wb") as file:
            file.truncate(SIZE)
    if others:
        (root / "normal").write_bytes(b"x" * SIZE)
    result = duplicates(root)
    assert (result.files_compared, result.bytes_read) == (0, 0)
    assert result.unallocated_count == 2
    assert "2 files that use no space" in duplicates_text(result)


@pytest.mark.parametrize("kind", ["modified", "removed", "symlink", "fifo"])
def test_files_changed_since_the_scan_are_skipped(root: Path, kind: str) -> None:
    data = os.urandom(SIZE)
    for name in ("a", "b", "c"):
        (root / name).write_bytes(data)

    def change() -> None:
        path = root / "a"
        if kind == "modified":
            path.write_bytes(data)
            os.utime(path, (1, 1))
            return
        path.unlink()
        if kind == "symlink":
            path.symlink_to(root / "b")
        elif kind == "fifo":
            os.mkfifo(path)

    result = duplicates(root, change)
    assert result.skipped_count == 1
    assert result.skipped[0].path == bytes(root / "a")
    assert result.groups[0].paths == [bytes(root / "b"), bytes(root / "c")]


def test_read_rate_is_limited(root: Path) -> None:
    data = os.urandom(SIZE)
    (root / "a").write_bytes(data)
    (root / "b").write_bytes(data)
    start = time.monotonic()
    result = duplicates(root, rate=2_000_000)
    assert time.monotonic() - start >= result.bytes_read / 2_000_000 * 0.95


def test_formats(root: Path) -> None:
    for number in range(3):
        for copy in "ab":
            (root / f"private{number}{copy}").write_bytes(b"%d" % number * SIZE)
    result = duplicates(root, top=2)
    assert "... and 1 more groups" in duplicates_text(result)
    assert "do not mean that a copy is unneeded" in duplicates_text(result)
    assert duplicates_tsv(result).count("\n") == 4
    hidden = duplicates(root, anonymous=True)
    for text in map(lambda f: f(hidden), (duplicates_text, duplicates_json)):
        assert "private" not in text
