import errno
import io
import os
import pwd
import subprocess
from pathlib import Path
from typing import Any

import pytest

from mbitools_storage.cli import main
from mbitools_storage.listing import FIND_FORMAT, Listing, ListingError
from mbitools_storage.records import Batch

ROOT = b"d 4096 8 100.5000000000 0 0 1 2 3 ann /data\0"


def read(data: bytes) -> Batch:
    (batch,) = Listing(io.BytesIO(data))
    return batch


def test_gives_the_same_results_as_a_scan(
    tree: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    (tree / "odd \n name\\").mkdir()
    (tree / "odd \n name\\" / "x y").write_text("x")
    found = tmp_path / "list"
    with found.open("wb") as file:
        command = ["find", str(tree), "-xdev", "-printf", FIND_FORMAT]
        subprocess.run(command, stdout=file, check=True)
    assert main(["import", str(found), "-o", str(tmp_path / "a")]) == 0
    assert main(["scan", str(tree), "-o", str(tmp_path / "b")]) == 0
    capsys.readouterr()
    results = []
    for name in "ab":
        for command_name in ("summary", "findings"):
            path = str(tmp_path / name)
            assert main([command_name, path, "--format", "tsv"]) == 0
        results.append(capsys.readouterr().out)
    assert results[0] == results[1]
    assert main(["summary", str(tmp_path / "a")]) == 0
    assert "made from a list" in capsys.readouterr().out


def test_times_keep_nanoseconds() -> None:
    assert read(ROOT).directories[0].mtime_ns == 100_500_000_000
    old = read(ROOT.replace(b"100.5", b"-1.5"))
    assert old.directories[0].mtime_ns == -1_500_000_000


def test_other_filesystems_are_left_out() -> None:
    batch = read(
        ROOT
        + b"d 1 8 0.0 0 0 9 1 2 ann /data/other\0"
        + b"d 1 8 0.0 0 0 9 1 2 ann /data/other/sub\0"
        + b"f 1 8 0.0 0 0 9 1 1 ann /data/other/sub/file\0"
        + b"f 1 8 0.0 0 0 1 1 1 ann /data/file\0"
    )
    assert len(batch.directories) == 1
    assert [f.name for f in batch.files] == [b"file"]
    assert [o.reason for o in batch.omissions] == ["boundary"]


@pytest.mark.parametrize(
    ("data", "message"),
    [
        (b"", "empty"),
        (b"/data\0", "record 1: unexpected format"),
        (ROOT[:-1], "cut off"),
        (ROOT.replace(b"d ", b"f "), "first item"),
        (ROOT.replace(b"/data", b"data"), "unexpected format"),
        (
            ROOT + b"f 1 8 0.0 0 0 1 1 1 ann /data/a/b\0",
            "record 2: an item comes before",
        ),
        (ROOT + b"f 1 8 0.0 0 0 1 1 1 ann /other\0", "another root"),
        (ROOT + ROOT.replace(b"/data", b"/data/a") * 2, "listed twice"),
    ],
)
def test_bad_lists_are_rejected(data: bytes, message: str) -> None:
    with pytest.raises(ListingError, match=message):
        list(Listing(io.BytesIO(data)))


def test_bad_list_is_reported_without_a_traceback(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    (tmp_path / "list").write_bytes(b"/data\n")
    output = tmp_path / "s"
    assert main(["import", str(tmp_path / "list"), "-o", str(output)]) == 1
    assert "error: the list is cut off" in capsys.readouterr().err
    assert not output.exists()


def test_list_without_separators_is_rejected_early() -> None:
    stream = io.BytesIO(b"x" * (8 * 1024**2))
    with pytest.raises(ListingError, match="too long"):
        list(Listing(stream))
    assert stream.tell() <= 3 * 1024**2


def test_owner_names_come_from_the_list(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    uid = os.getuid()
    here = pwd.getpwuid(uid).pw_name
    other = uid + 54321
    (tmp_path / "list").write_bytes(
        b"d 1 8 0.0 %d 0 1 2 3 Ann Lee /none\0" % uid
        + b"f 1 8 0.0 %d 0 1 3 1 Ann Lee /none/a\0" % uid
        + b"f 1 8 0.0 %d 0 1 4 1 %d /none/b\0" % (other, other)
    )
    snapshot = str(tmp_path / "s")
    assert main(["import", str(tmp_path / "list"), "-o", snapshot]) == 0
    assert main(["summary", snapshot]) == 0
    text = capsys.readouterr().out
    assert f"Ann Lee ({uid})" in text
    assert f"{here} ({uid})" not in text
    assert f"{other} ({other})" in text


def test_root_that_cannot_be_examined_is_accepted(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    (tmp_path / "list").write_bytes(ROOT.replace(b"/data", b"/closed/lab"))
    real = os.stat

    def stat(path: Any, **options: Any) -> os.stat_result:
        if os.fspath(path) == "/closed/lab":
            raise PermissionError(errno.EACCES, "Permission denied")
        return real(path, **options)

    monkeypatch.setattr(os, "stat", stat)
    snapshot = str(tmp_path / "s")
    assert main(["import", str(tmp_path / "list"), "-o", snapshot]) == 0
    assert main(["report", snapshot, "-o", str(tmp_path / "r.html")]) == 0
