"""Regression tests for the audit before version 0.1.0."""

import json
import os
import signal
import sqlite3
import subprocess
import sys
import time
from collections.abc import Callable
from contextlib import closing
from pathlib import Path
from typing import Any

import pytest

from mbitools_storage import cli
from mbitools_storage.cli import main
from mbitools_storage.records import DirectoryRecord, FileRecord
from mbitools_storage.scanner import Scanner

Capture = pytest.CaptureFixture[str]
COMMANDS = (["summary"], ["findings"], ["duplicates"], ["report", "-o", "OUT"])


@pytest.fixture
def snapshot(tree: Path, tmp_path: Path) -> Path:
    path = tmp_path / "s"
    assert main(["scan", str(tree), "-o", str(path)]) == 0
    return path


def run(*arguments: str, **environment: str) -> subprocess.CompletedProcess[bytes]:
    command = [sys.executable, "-m", "mbitools_storage", *arguments]
    return subprocess.run(
        command, capture_output=True, env={**os.environ, **environment}
    )


@pytest.mark.parametrize(
    "statement",
    [
        "UPDATE files SET size = 'big' WHERE rowid IS NULL OR 1",
        "UPDATE files SET size = -1",
        "UPDATE files SET allocated = 1.5",
        "UPDATE files SET kind = 'door'",
        "UPDATE files SET mtime_ns = 'today'",
        "UPDATE directories SET name = 'text' WHERE id > 1",
        "UPDATE directories SET allocated = 'x'",
        "INSERT INTO omissions VALUES (1, NULL, 'mood', '')",
        "UPDATE metadata SET value = '{' WHERE key = 'started_at'",
        "DELETE FROM directories",
        "DROP TABLE owners",
    ],
)
def test_damaged_snapshots_give_a_message(
    snapshot: Path, tmp_path: Path, capsys: Capture, statement: str
) -> None:
    with closing(sqlite3.connect(snapshot)) as db:
        db.execute(statement.replace(" WHERE rowid IS NULL OR 1", ""))
        db.commit()
    for command, *options in COMMANDS:
        options = [str(tmp_path / "out") if o == "OUT" else o for o in options]
        capsys.readouterr()
        assert main([command, str(snapshot), *options]) == 1
        assert "error: " in capsys.readouterr().err


def test_names_print_in_any_locale(tree: Path, tmp_path: Path) -> None:
    (tree / "données ☃").mkdir()
    snapshot = str(tmp_path / "s")
    assert main(["scan", str(tree), "-o", snapshot]) == 0
    latin = {"PYTHONIOENCODING": "latin-1", "PYTHONUTF8": "0"}
    text = run("summary", snapshot, **latin)
    assert (text.returncode, text.stderr) == (0, b"")
    assert "données \\u2603".encode("latin-1") in text.stdout
    tsv = run("summary", snapshot, "--format", "tsv", **latin)
    assert "données ☃".encode() in tsv.stdout


def test_termination_is_reported(tmp_path: Path) -> None:
    for number in range(50):
        (tmp_path / "t" / str(number)).mkdir(parents=True)
    output = tmp_path / "s"
    command = [sys.executable, "-m", "mbitools_storage", "scan", str(tmp_path / "t")]
    command += ["-o", str(output), "--max-rate", "10"]
    process = subprocess.Popen(command, stderr=subprocess.PIPE)
    while not output.exists():
        time.sleep(0.01)
    time.sleep(0.2)
    process.send_signal(signal.SIGTERM)
    _, message = process.communicate(timeout=10)
    assert process.returncode == 143
    assert b"the snapshot is incomplete" in message
    assert b"terminated" in message
    refused = run("summary", str(output))
    assert refused.returncode == 1
    assert b"did not finish" in refused.stderr
    again = run("scan", str(tmp_path / "t"), "-o", str(output))
    assert b"already exists" in again.stderr


def test_output_on_another_filesystem_below_the_root_is_accepted(
    tree: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    mounted = tree / "empty"
    real = os.stat

    def stat(path: Any, **options: Any) -> os.stat_result:
        info = real(path, **options)
        if not isinstance(path, int) and os.fspath(path) == str(mounted):
            return os.stat_result([*info[:2], info.st_dev + 1, *info[3:]])
        return info

    with pytest.raises(cli._UserError):
        cli._new_file(mounted / "s", tree)
    monkeypatch.setattr(os, "stat", stat)
    assert cli._new_file(mounted / "s", tree) == mounted / "s"


@pytest.mark.parametrize("name", ["back\\slash", "new\nline", "bad\udcff"])
def test_root_is_escaped_once(tmp_path: Path, capsys: Capture, name: str) -> None:
    (tmp_path / name).mkdir()
    snapshot = str(tmp_path / "s")
    assert main(["scan", str(tmp_path / name), "-o", snapshot]) == 0
    capsys.readouterr()
    assert main(["summary", snapshot]) == 0
    escaped = name.replace("\\", "\\\\").replace("\n", "\\n").replace("\udcff", "\\xff")
    assert capsys.readouterr().out.startswith(f"Root:         {tmp_path}/{escaped}\n")
    assert main(["summary", snapshot, "--format", "json"]) == 0
    scan = json.loads(capsys.readouterr().out)["scan"]
    if name.isascii():
        assert scan["root"] == f"{tmp_path}/{name}"
    else:
        assert "root_base64" in scan


@pytest.mark.parametrize(
    "record",
    [
        b"f 9223372036854775808 8 0.0 0 0 1 4 1 ann /q/x\0",
        b"f 1 36028797018963968 0.0 0 0 1 4 1 ann /q/x\0",
        b"f 1 8 0.0 0 0 1 18446744073709551616 1 ann /q/x\0",
    ],
)
def test_impossible_numbers_in_a_list(
    tmp_path: Path, capsys: Capture, record: bytes
) -> None:
    (tmp_path / "l").write_bytes(b"d 1 8 0.0 0 0 1 2 3 ann /q\0" + record)
    assert main(["import", str(tmp_path / "l"), "-o", str(tmp_path / "s")]) == 1
    assert "record 2: a number is too large" in capsys.readouterr().err


def test_imported_list_shows_only_its_own_date(tmp_path: Path, capsys: Capture) -> None:
    (tmp_path / "l").write_bytes(b"d 1 8 0.0 0 0 1 2 3 ann /q\0")
    os.utime(tmp_path / "l", (10**9, 10**9))
    assert main(["import", str(tmp_path / "l"), "-o", str(tmp_path / "s")]) == 0
    assert main(["summary", str(tmp_path / "s")]) == 0
    text = capsys.readouterr().out
    assert "Listed:       2001-09-09T01:46:40+00:00\n" in text
    assert "Scanned" not in text


@pytest.mark.parametrize(
    "arguments",
    [
        ["findings", "s", "--min-size", "9999999999T"],
        ["findings", "s", "--older-than", "99999999999"],
        ["summary", "s", "--top", "99999999999"],
    ],
)
def test_huge_options_are_usage_errors(arguments: list[str]) -> None:
    with pytest.raises(SystemExit) as exit_info:
        main(arguments)
    assert exit_info.value.code == 2


def test_system_errors_are_readable(tmp_path: Path, capsys: Capture) -> None:
    assert main(["scan", str(tmp_path / "no\x1b"), "-o", str(tmp_path / "s")]) == 1
    error = capsys.readouterr().err
    assert error.endswith(f"error: No such file or directory: {tmp_path}/no\\x1b\n")


def test_failed_report_is_called_incomplete(
    snapshot: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: Capture
) -> None:
    real: Callable[..., Any] = os.fdopen

    def full(*arguments: Any, **options: Any) -> Any:
        file = real(*arguments, **options)

        def write(_: str) -> int:
            raise OSError(28, "No space left on device")

        file.write = write
        return file

    monkeypatch.setattr(os, "fdopen", full)
    assert main(["report", str(snapshot), "-o", str(tmp_path / "r")]) == 1
    error = capsys.readouterr().err
    assert "the report is incomplete" in error
    assert "No space left on device" in error


def test_anonymous_comparison(tree: Path, tmp_path: Path, capsys: Capture) -> None:
    paths = [str(tmp_path / "a"), str(tmp_path / "b")]
    assert main(["scan", str(tree), "-o", paths[0], "--exclude", "nothing"]) == 0
    (tree / "project" / "raw" / "more").write_bytes(b"x" * 10_000)
    other = tree.rename(tmp_path / "secret")
    assert main(["scan", str(other), "-o", paths[1]]) == 0
    capsys.readouterr()
    for output_format in ("text", "json", "tsv"):
        options = ["--anonymous", "--format", output_format]
        assert main(["compare", *paths, *options]) == 0
        captured = capsys.readouterr()
        everything = captured.out + captured.err
        assert "different roots" in everything
        assert "different exclusions" in everything
        for name in ("project", "raw", "secret", "tree", "nothing"):
            assert name not in everything
        # The same directory has the same code in both snapshots.
        assert "removed" not in captured.out


def test_summary_counts_files_that_may_be_offline(
    tmp_path: Path, capsys: Capture
) -> None:
    root = tmp_path / "t"
    root.mkdir()
    (root / "full").write_bytes(b"x" * 100_000)
    for name, size in (("tape", 10**6), ("small", 1000)):
        with (root / name).open("wb") as file:
            file.truncate(size)
    (root / "link").hardlink_to(root / "tape")
    with (root / "linked small").open("wb") as file:
        file.truncate(1000)
    (root / "again").hardlink_to(root / "linked small")
    snapshot = str(tmp_path / "s")
    assert main(["scan", str(root), "-o", snapshot]) == 0
    capsys.readouterr()
    assert main(["summary", snapshot]) == 0
    assert "1 files (976.6 KiB apparent) use no space" in capsys.readouterr().out
    assert main(["report", snapshot, "-o", str(tmp_path / "r")]) == 0
    assert "use no space here" in (tmp_path / "r").read_text()


def test_a_growing_file_is_not_followed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: Capture
) -> None:
    root = tmp_path / "t"
    root.mkdir()
    for name in ("a", "b"):
        (root / name).write_bytes(b"x" * 200_000)
    assert main(["scan", str(root), "-o", str(tmp_path / "s")]) == 0
    reads = []

    def endless(_: int, amount: int, offset: int) -> bytes:
        reads.append(offset)
        assert len(reads) < 20
        return b"x" * min(amount, 150_000)

    monkeypatch.setattr(os, "pread", endless)
    options = ["--min-size", "1"]
    assert main(["duplicates", str(tmp_path / "s"), *options]) == 3
    assert "changed while it was read" in capsys.readouterr().out


def test_batch_logs_show_progress(
    tree: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: Capture
) -> None:
    monkeypatch.setattr(cli, "_LOG_INTERVAL", 0.0)
    assert main(["scan", str(tree), "-o", str(tmp_path / "s")]) == 0
    assert "entries so far" in capsys.readouterr().err


def test_several_scans_at_the_same_time(tree: Path, tmp_path: Path) -> None:
    command = [sys.executable, "-m", "mbitools_storage", "scan", str(tree), "-o"]
    processes = [
        subprocess.Popen([*command, str(tmp_path / str(number))]) for number in range(4)
    ]
    assert [process.wait() for process in processes] == [0] * 4
    results = {
        run("compare", str(tmp_path / "0"), str(tmp_path / str(number))).stdout
        for number in range(1, 4)
    }
    assert all(b"changed)" not in r and b"+0 B" in r for r in results)
    # Two scans cannot write the same snapshot.
    processes = [subprocess.Popen([*command, str(tmp_path / "x")]) for _ in range(3)]
    assert sorted(process.wait() for process in processes) == [0, 1, 1]


def test_linked_special_files_are_not_classified_by_name(
    tmp_path: Path, capsys: Capture
) -> None:
    root = tmp_path / "t"
    root.mkdir()
    os.mkfifo(root / "pipe.bam")
    (root / "again.bam").hardlink_to(root / "pipe.bam")
    assert main(["scan", str(root), "-o", str(tmp_path / "s")]) == 0
    capsys.readouterr()
    assert main(["summary", str(tmp_path / "s")]) == 0
    text = capsys.readouterr().out
    assert "Symlink or special file (1)" in text
    assert "BAM (1)" not in text


def test_record_types_match_the_schema(tree: Path) -> None:
    """The scanner must never produce values that the structure check refuses."""
    from mbitools_storage.filesystem import detect

    for batch in Scanner(bytes(tree), detect(bytes(tree))):
        for record in (*batch.directories, *batch.files):
            assert isinstance(record, DirectoryRecord | FileRecord)
            assert record.allocated >= 0


def test_help_shows_a_find_command_that_works(tree: Path, tmp_path: Path) -> None:
    lines = run("import", "--help").stdout.decode().split("\n")
    (command,) = [line for line in lines if line.startswith("  find ")]
    command = command.replace("/data/project", str(tree))
    subprocess.run(["bash", "-c", command], cwd=tmp_path, check=True)
    result = run("import", str(tmp_path / "project.list"), "-o", str(tmp_path / "s"))
    assert result.returncode == 0


def test_errors_without_a_path_are_readable() -> None:
    assert cli._describe(OSError(5, "Input/output error", 7)) == "Input/output error"
