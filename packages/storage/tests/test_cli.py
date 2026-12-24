import json
import subprocess
import sys
from importlib.metadata import version
from pathlib import Path

import pytest

from mbitools_storage import __version__
from mbitools_storage.cli import main


def test_version_matches_installed_metadata(
    capsys: pytest.CaptureFixture[str],
) -> None:
    with pytest.raises(SystemExit) as exit_info:
        main(["--version"])
    assert exit_info.value.code == 0
    assert capsys.readouterr().out == f"mbi-storage {version('mbitools-storage')}\n"
    assert version("mbitools-storage") == __version__


def test_without_arguments_prints_help(capsys: pytest.CaptureFixture[str]) -> None:
    assert main([]) == 0
    assert "scan" in capsys.readouterr().out


@pytest.mark.parametrize(
    "arguments",
    [
        ["--delete"],
        ["scan", "/"],
        ["scan", "/", "-o", "x", "--threads", "0"],
        ["scan", "/", "-o", "x", "--threads", "65"],
        ["scan", "/", "-o", "x", "--max-rate", "fast"],
        ["summary", "x", "--format", "xml"],
    ],
)
def test_usage_errors(arguments: list[str]) -> None:
    with pytest.raises(SystemExit) as exit_info:
        main(arguments)
    assert exit_info.value.code == 2


def test_scan_then_summary(
    tree: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    snapshot = tmp_path / "s.sqlite"
    assert main(["scan", str(tree), "-o", str(snapshot), "--exclude", "empty"]) == 0
    assert capsys.readouterr().out == ""

    assert main(["summary", str(snapshot), "--format", "json", "--top", "1"]) == 0
    document = json.loads(capsys.readouterr().out)
    assert document["scan"]["root"] == str(tree)
    assert document["scan"]["exclude"] == ["empty"]
    assert document["scan"]["finished_at"] >= document["scan"]["started_at"]
    assert document["total"]["files"] == 8
    assert len(document["largest_files"]) == 1

    for name in ("text", "tsv"):
        assert main(["summary", str(snapshot), "--format", name]) == 0
        assert "reads.fastq.gz" in capsys.readouterr().out


def test_snapshot_inside_the_scanned_tree_is_refused(
    tree: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    alias = tmp_path / "alias"
    alias.symlink_to(tree / "empty")
    for parent in (tree, tree / "empty", alias):
        assert main(["scan", str(tree), "-o", str(parent / "s.sqlite")]) == 1
        assert "must be outside" in capsys.readouterr().err
    assert not list(tree.rglob("s.sqlite"))


def test_existing_output_is_refused(
    tree: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    output = tmp_path / "existing"
    output.write_text("keep")
    assert main(["scan", str(tree), "-o", str(output)]) == 1
    assert "never replaced" in capsys.readouterr().err
    assert output.read_text() == "keep"


def test_bad_roots_are_refused(tree: Path, tmp_path: Path) -> None:
    for root in (tree / "missing", tree / "project" / "notes.txt"):
        assert main(["scan", str(root), "-o", str(tmp_path / "s")]) == 1
    assert not (tmp_path / "s").exists()


def test_errors_change_the_exit_status(
    tree: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    def fail(*_: object) -> int:
        raise PermissionError(13, "denied")

    monkeypatch.setattr("mbitools_storage.scanner.Scanner._open", fail)
    assert main(["scan", str(tree), "-o", str(tmp_path / "s")]) == 3
    assert "could not be read" in capsys.readouterr().err


def test_interrupt_is_reported(
    tree: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    def interrupt(*_: object) -> None:
        raise KeyboardInterrupt

    monkeypatch.setattr("mbitools_storage.snapshot.SnapshotWriter.add", interrupt)
    assert main(["scan", str(tree), "-o", str(tmp_path / "s")]) == 130
    assert "incomplete" in capsys.readouterr().err


def test_closed_pipe_is_not_an_error_message(tree: Path, tmp_path: Path) -> None:
    snapshot = tmp_path / "s"
    main(["scan", str(tree), "-o", str(snapshot)])
    command = f'"{sys.executable}" -m mbitools_storage summary "{snapshot}" | true'
    result = subprocess.run(["bash", "-c", command], capture_output=True, check=True)
    assert result.stderr == b""
