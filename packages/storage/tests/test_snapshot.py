import sqlite3
import stat
from collections.abc import Iterator
from pathlib import Path

import pytest

from mbitools_storage.records import (
    ROOT_ID,
    Batch,
    DirectoryRecord,
    FileKind,
    FileRecord,
    Omission,
)
from mbitools_storage.snapshot import (
    SnapshotError,
    open_snapshot,
    read_metadata,
    write_snapshot,
)
from mbitools_storage.summary import Summary, summarize
from mbitools_storage.view import View


def directory(id: int, parent: int | None, name: bytes) -> DirectoryRecord:
    return DirectoryRecord(id, parent, name, 0, 0, 0, 0)


def file(
    directory_id: int,
    name: bytes,
    size: int,
    allocated: int,
    *,
    inode: int = 1,
    nlink: int = 1,
    device: int = 1,
    mtime_ns: int = 0,
    kind: FileKind = "file",
) -> FileRecord:
    return FileRecord(
        directory_id,
        name,
        kind,
        size,
        allocated,
        mtime_ns,
        0,
        0,
        device,
        inode,
        nlink,
    )


def summary_of(path: Path, *batches: Batch, top: int = 10) -> Summary:
    """Summarize records from a source that is not the scanner."""
    write_snapshot(path, batches, dict)
    db = open_snapshot(path)
    try:
        return summarize(View(db), top)
    finally:
        db.close()


def test_accepts_any_source_in_any_order(tmp_path: Path) -> None:
    summary = summary_of(
        tmp_path / "s",
        Batch(files=[file(7, b"b", 10, 512)]),
        Batch(directories=[directory(7, ROOT_ID, b"sub")]),
        Batch(
            directories=[directory(ROOT_ID, None, b"/data")],
            omissions=[Omission(7, b"x", "error", "EIO")],
        ),
    )
    assert summary.total.allocated_bytes == 512
    assert summary.files[0].path == b"/data/sub/b"
    assert summary.omissions[0].path == b"/data/sub/x"


def test_paths_below_the_filesystem_root(tmp_path: Path) -> None:
    summary = summary_of(
        tmp_path / "s",
        Batch(
            directories=[directory(1, None, b"/"), directory(2, 1, b"data")],
            files=[file(1, b"a", 1, 2), file(2, b"b", 1, 1)],
        ),
    )
    assert [item.path for item in summary.files] == [b"/a", b"/data/b"]
    assert {item.path for item in summary.directories} == {b"/", b"/data"}


def test_unsigned_identifiers_and_corrupt_timestamps(tmp_path: Path) -> None:
    # Parallel and network filesystems can use all 64 bits of an inode number.
    largest = 2**64 - 1
    summary = summary_of(
        tmp_path / "s",
        Batch(
            directories=[directory(ROOT_ID, None, b"/data")],
            files=[
                file(1, b"b", 5, 512, inode=largest, device=largest, nlink=2),
                file(1, b"a", 5, 512, inode=largest, device=largest, nlink=2),
                file(1, b"c", 5, 512, inode=2**63, mtime_ns=2**70),
            ],
        ),
    )
    assert summary.total.files == 2
    assert [item.path for item in summary.files] == [b"/data/a", b"/data/c"]


def test_same_inode_on_two_devices_is_two_files(tmp_path: Path) -> None:
    summary = summary_of(
        tmp_path / "s",
        Batch(
            directories=[directory(ROOT_ID, None, b"/data")],
            files=[
                file(1, b"a", 5, 512, nlink=2, device=1),
                file(1, b"b", 5, 512, nlink=2, device=2),
            ],
        ),
    )
    assert summary.total.files == 2


def test_unreported_allocation_falls_back_to_apparent_size(tmp_path: Path) -> None:
    summary = summary_of(
        tmp_path / "s",
        Batch(
            directories=[directory(ROOT_ID, None, b"/data")],
            files=[file(1, b"small", 5, 0), file(1, b"large", 9, 0)],
        ),
    )
    assert not summary.allocation_reported
    assert summary.files[0].path == b"/data/large"


def test_ties_are_ordered_by_path(tmp_path: Path) -> None:
    files = [file(1, name, 1, 512) for name in (b"c", b"a", b"d", b"b")]
    root = directory(ROOT_ID, None, b"/data")
    summary = summary_of(tmp_path / "s", Batch(directories=[root], files=files), top=2)
    assert [item.path for item in summary.files] == [b"/data/a", b"/data/b"]


def test_snapshot_is_private_and_never_replaced(tmp_path: Path) -> None:
    path = tmp_path / "odd ?#%name.sqlite"
    write_snapshot(path, [], lambda: {"root": "/data"})
    assert stat.S_IMODE(path.stat().st_mode) == 0o600
    assert [item.name for item in tmp_path.iterdir()] == [path.name]
    db = open_snapshot(path)
    assert read_metadata(db) == {"root": "/data", "complete": True}
    db.close()
    content = path.read_bytes()
    with pytest.raises(FileExistsError):
        write_snapshot(path, [], dict)
    assert path.read_bytes() == content


def test_interrupted_snapshot_is_rejected(tmp_path: Path) -> None:
    def source() -> Iterator[Batch]:
        yield Batch(directories=[directory(ROOT_ID, None, b"/data")])
        raise KeyboardInterrupt

    with pytest.raises(KeyboardInterrupt):
        write_snapshot(tmp_path / "s", source(), dict)
    with pytest.raises(SnapshotError, match="did not finish"):
        open_snapshot(tmp_path / "s")


def test_other_files_are_rejected(tmp_path: Path) -> None:
    text = tmp_path / "text"
    text.write_text("not a database, but long enough to be checked" * 20)
    with pytest.raises(SnapshotError, match="cannot read"):
        open_snapshot(text)

    other = tmp_path / "other"
    db = sqlite3.connect(other)
    db.execute("CREATE TABLE t (x)")
    db.close()
    with pytest.raises(SnapshotError, match="not an MBITools"):
        open_snapshot(other)

    with pytest.raises(SnapshotError, match="does not exist"):
        open_snapshot(tmp_path / "missing")


def test_other_schema_versions_are_rejected(tmp_path: Path) -> None:
    path = tmp_path / "s"
    write_snapshot(path, [], dict)
    db = sqlite3.connect(path)
    db.execute("PRAGMA user_version = 99")
    db.close()
    with pytest.raises(SnapshotError, match="format 99 is not supported"):
        open_snapshot(path)


@pytest.mark.parametrize(
    "damage",
    [
        "UPDATE directories SET parent_id = 1 WHERE id = 1",
        "UPDATE directories SET parent_id = 3 WHERE id = 2",
        "UPDATE directories SET parent_id = 99 WHERE id = 3",
        "UPDATE files SET directory_id = 99",
        "INSERT INTO omissions VALUES (99, NULL, 'error', 'EIO')",
        "DELETE FROM directories",
    ],
)
def test_damaged_directory_trees_are_rejected(tmp_path: Path, damage: str) -> None:
    path = tmp_path / "s"
    directories = [directory(1, None, b"/d"), directory(2, 1, b"a")]
    directories.append(directory(3, 2, b"b"))
    write_snapshot(
        path, [Batch(directories=directories, files=[file(3, b"f", 1, 1)])], dict
    )
    with sqlite3.connect(path) as db:
        db.execute(damage)
    db.close()
    db = open_snapshot(path)
    with pytest.raises(SnapshotError, match="damaged"):
        View(db)
    db.close()
