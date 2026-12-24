"""Check that scanning does not change the scanned tree (docs/adr/0002)."""

import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from mbitools_storage.cli import main


def fingerprint(root: Path) -> dict[str, tuple[object, ...]]:
    result: dict[str, tuple[object, ...]] = {}
    for path in [root, *sorted(root.rglob("*"))]:
        info = path.lstat()
        content = path.read_bytes() if path.is_file() else None
        # Any change to a file's metadata also updates st_ctime_ns.
        result[str(path)] = (
            info.st_mode,
            info.st_uid,
            info.st_gid,
            info.st_size,
            info.st_ino,
            info.st_nlink,
            info.st_mtime_ns,
            info.st_ctime_ns,
            content,
        )
    return result


def test_tree_is_unchanged(tree: Path, tmp_path: Path) -> None:
    before = fingerprint(tree)
    snapshot = tmp_path / "s.sqlite"
    assert main(["scan", str(tree), "-o", str(snapshot)]) == 0
    for command in ("summary", "findings", "duplicates"):
        assert main([command, str(snapshot)]) == 0
    assert main(["report", str(snapshot), "-o", str(tmp_path / "r.html")]) == 0
    assert fingerprint(tree) == before


def test_access_times_of_own_directories_are_kept(tree: Path, tmp_path: Path) -> None:
    os.utime(tree, (1_000_000_000, tree.stat().st_mtime))
    assert main(["scan", str(tree), "-o", str(tmp_path / "s.sqlite")]) == 0
    assert tree.stat().st_atime == 1_000_000_000


@pytest.mark.skipif(not shutil.which("strace"), reason="strace is not installed")
@pytest.mark.parametrize("command", ["scan", "duplicates", "report"])
def test_system_calls_only_write_to_the_output(
    tree: Path, tmp_path: Path, command: str
) -> None:
    trace, output = tmp_path / "trace", tmp_path / "output"
    (tree / "copy.gz").write_bytes((tree / "project/raw/reads.fastq.gz").read_bytes())
    snapshot = tmp_path / "s.sqlite"
    assert main(["scan", str(tree), "-o", str(snapshot)]) == 0
    arguments = {
        "scan": [str(tree), "-o", str(output)],
        "duplicates": [str(snapshot), "--min-size", "1"],
        "report": [str(snapshot), "-o", str(output)],
    }[command]
    # All calls that take a path, plus those that can change a file by descriptor.
    calls = "trace=%file,fchmod,fchown,ftruncate,fallocate,fsetxattr,fremovexattr"
    program = [
        *("strace", "-f", "-y", "-s", "4096", "-o", str(trace), "-e", calls),
        *(sys.executable, "-B", "-m", "mbitools_storage", command, *arguments),
    ]
    subprocess.run(program, check=True, capture_output=True)
    lines = trace.read_text().splitlines()

    opened = [line for line in lines if str(tree) in line and "O_RDONLY" in line]
    assert any("O_DIRECTORY" in line for line in opened) == (command == "scan")
    assert any("reads.fastq.gz" in line for line in opened) == (command == "duplicates")
    writing = re.compile(r"O_WRONLY|O_RDWR|O_CREAT|O_TRUNC|O_APPEND")
    read_only = re.compile(
        r"^\d+ +(open|openat|openat2|stat|lstat|statx|newfstatat|access|faccessat2?"
        r"|readlink|readlinkat|[lf]?getxattr|getcwd|execve|statfs)\("
    )
    for line in lines:
        if (
            f'"{output}"' in line
            or f"<{output}>" in line
            or "/dev/null" in line
            or not re.match(r"^\d+ +\w+\(", line)
        ):
            continue
        assert read_only.match(line), line
        assert not writing.search(line), line
