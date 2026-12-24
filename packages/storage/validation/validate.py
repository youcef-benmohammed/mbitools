"""Check MBITools Storage on a real filesystem, with synthetic files only.

`basic` creates a new directory and checks scanning, totals and duplicates in it.
`offline` checks that files which an administrator has moved to tape stay there.
Both print one JSON document without paths, computer names or user names.
See docs/storage/validation.md.
"""

import argparse
import hashlib
import json
import os
import platform
import shlex
import shutil
import signal
import subprocess
import sys
import tempfile
import time
from collections.abc import Callable
from pathlib import Path

FIND_FORMAT = r"%y %s %b %T@ %U %G %D %i %n %u %p\0"


class Problem(Exception):
    """A check did not give the expected result."""


class Skip(Exception):
    """A check is impossible here."""


def expect(condition: object, message: str) -> None:
    if not condition:
        raise Problem(message)


def storage(*arguments: object, status: int = 0) -> str:
    """Run mbi-storage, check its exit status and return its output."""
    command = ["mbi-storage", *map(str, arguments)]
    done = subprocess.run(command, capture_output=True, text=True)
    detail = f"{arguments[0]} gave status {done.returncode}: {done.stderr.strip()}"
    expect(done.returncode == status, detail)
    return done.stdout


def document(*arguments: object, status: int = 0) -> dict:
    return json.loads(storage(*arguments, "--format", "json", status=status))


class Checks:
    """Run checks in order and keep their results."""

    def __init__(self) -> None:
        self.results: list[dict[str, object]] = []

    def run(self, name: str, check: Callable[[], object]) -> None:
        try:
            detail, result = check(), "pass"
        except Skip as reason:
            detail, result = str(reason), "skipped"
        except Problem as problem:
            detail, result = str(problem), "FAIL"
        entry = {"check": name, "result": result}
        if detail is not None:
            entry["detail"] = detail
        self.results.append(entry)
        print(f"{result:8} {name}: {detail or ''}", file=sys.stderr)

    def finish(self, filesystem: object) -> None:
        report = {
            "filesystem": filesystem,
            "kernel": platform.release(),
            "python": platform.python_version(),
            "version": storage("--version").strip(),
            "date": time.strftime("%Y-%m-%d", time.gmtime()),
            "checks": self.results,
        }
        print(json.dumps(report, indent=2))
        sys.exit(any(entry["result"] == "FAIL" for entry in self.results))


def create(root: Path) -> None:
    """Create files that make size calculations difficult."""
    for name in ("raw", "results/a", "results/b", "many", "odd \n name"):
        (root / name).mkdir(parents=True)
    for number in range(3):
        (root / "raw" / f"s{number}.fastq.gz").write_bytes(os.urandom(3_000_000))
    copied = os.urandom(5_000_000)
    for name in ("a", "b"):
        (root / "results" / name / "aligned.bam").write_bytes(copied)
    (root / "results" / "linked.bam").hardlink_to(root / "results/a/aligned.bam")
    with (root / "results" / "sparse.dat").open("wb") as file:
        file.write(b"x")
        file.truncate(50_000_000)
    for number in range(500):
        (root / "many" / f"{number}.txt").write_text("small")
    (root / "loop").symlink_to(root)
    (root / "odd \n name" / "x y").write_text("text")
    os.sync()


def state(root: Path) -> dict[str, tuple[object, ...]]:
    """Everything about the tree that a read-only tool must not change."""
    found: dict[str, tuple[object, ...]] = {}
    for directory, names, files in os.walk(root):
        for name in (".", *names, *files):
            path = Path(directory) / name
            info = path.lstat()
            values = [info.st_mode, info.st_size, info.st_mtime_ns, info.st_nlink]
            if path.is_file() and not path.is_symlink():
                values.append(hashlib.sha256(path.read_bytes()).hexdigest())
            found[os.fspath(path)] = tuple(values)
    return found


def basic(arguments: argparse.Namespace) -> None:
    root: Path = arguments.directory
    root.mkdir()
    root = root.resolve()
    create(root)
    before = state(root)
    checks = Checks()
    with tempfile.TemporaryDirectory(dir=arguments.work) as scratch:
        work = Path(scratch)
        snapshot = work / "scan"
        summary: dict = {}

        def scan() -> object:
            storage("scan", root, "-o", snapshot)
            summary.update(document("summary", snapshot))
            return None

        def counts() -> object:
            total = summary["total"]
            # 3 raw, 2 copies, 1 sparse, 500 small, 1 symlink, 1 odd; not the link.
            expect(total["files"] == 508, f"{total['files']} files, not 508")
            expect(total["directories"] == 7, f"{total['directories']} directories")
            return None

        def same_as_du() -> object:
            # Some filesystems report the space used only after some time.
            for _ in range(10):
                command = ["du", "-s", "--block-size=1", root]
                used = int(subprocess.check_output(command).split()[0])
                again = work / f"du{time.monotonic_ns()}"
                storage("scan", root, "-o", again)
                counted = document("summary", again)["total"]["allocated_bytes"]
                if used == counted:
                    return f"{counted} bytes"
                time.sleep(3)
            raise Problem(f"du says {used}, scan says {counted}")

        def same_as_list() -> object:
            listed = work / "list"
            command = ["find", root, "-xdev", "-printf", FIND_FORMAT]
            with listed.open("wb") as stream:
                subprocess.run(command, stdout=stream, check=True)
            storage("import", listed, "-o", work / "listed")
            storage("scan", root, "-o", work / "fresh")
            changes = document("compare", work / "fresh", work / "listed")
            expect(changes["changed_count"] == 0, "the list and scan differ")
            return None

        def duplicates() -> object:
            result = document("duplicates", work / "fresh")
            detail = (
                f"{result['group_count']} groups, not read: "
                f"{result['not_read']['partly_stored']['files']} partly stored, "
                f"{result['not_read']['maybe_offline']['files']} maybe offline"
            )
            expect(result["group_count"] == 1, detail)
            expect(len(result["groups"][0]["files"]) == 2, "wrong number of copies")
            return detail

        def unreadable() -> object:
            if os.geteuid() == 0:
                raise Skip("root can read everything")
            closed = root / "many"
            closed.chmod(0)
            try:
                storage("scan", root, "-o", work / "partial", status=3)
                result = document("summary", work / "partial")
                expect(result["omission_counts"]["error"] == 1, "no error is counted")
            finally:
                closed.chmod(before[str(root / "many")][0] & 0o777)
            return None

        def concurrent() -> object:
            outputs = [work / f"concurrent{number}" for number in range(4)]
            command = ["mbi-storage", "scan", str(root), "-o"]
            running = [subprocess.Popen([*command, str(o)]) for o in outputs]
            expect(not any(p.wait() for p in running), "a concurrent scan failed")
            for other in outputs[1:]:
                changes = document("compare", outputs[0], other)
                expect(changes["changed_count"] == 0, "concurrent scans differ")
            return None

        def terminated() -> object:
            output = work / "stopped"
            command = ["mbi-storage", "scan", str(root), "-o", str(output)]
            process = subprocess.Popen(
                [*command, "--max-rate", "20"], stderr=subprocess.PIPE
            )
            while not output.exists():
                time.sleep(0.01)
            time.sleep(1)
            process.send_signal(signal.SIGTERM)
            process.communicate(timeout=60)
            expect(process.returncode == 143, f"status {process.returncode}")
            storage("summary", output, status=1)
            return None

        def snapshot_on_this_filesystem() -> object:
            output = root.parent / f"{root.name}.sqlite"
            storage("scan", root, "-o", output)
            storage("summary", output)
            storage("scan", root, "-o", root / "inside", status=1)
            expect(not (root / "inside").exists(), "a file was created in the tree")
            return "remove the snapshot next to the directory when you have finished"

        def unchanged() -> object:
            expect(state(root) == before, "the tree has changed")
            return None

        checks.run("scan", scan)
        if not summary:
            checks.finish(None)
        checks.run("each file is counted once", counts)
        checks.run("space used is the same as du", same_as_du)
        checks.run("a find list gives the same result", same_as_list)
        checks.run("duplicates are confirmed", duplicates)
        checks.run("unreadable directories are reported", unreadable)
        checks.run("scans can run at the same time", concurrent)
        checks.run("a terminated scan is refused", terminated)
        checks.run("snapshots work on this filesystem", snapshot_on_this_filesystem)
        checks.run("nothing in the tree has changed", unchanged)
        checks.finish(summary["scan"]["filesystem_type"])


def offline(arguments: argparse.Namespace) -> None:
    files = [path.resolve(strict=True) for path in arguments.files]
    if len({path.parent for path in files}) != 1 or len(files) < 2:
        sys.exit("give at least two files from one directory")
    if len({path.stat().st_size for path in files}) != 1:
        sys.exit("the files must have the same size")
    root = files[0].parent
    if {path.resolve() for path in root.iterdir()} != set(files):
        sys.exit("the directory must hold only these files")
    query = shlex.split(arguments.state_command)

    def states() -> list[tuple[int, str]]:
        """Blocks and state of each file, from commands that do not read it."""
        return [
            (
                path.stat().st_blocks,
                subprocess.check_output([*query, path], text=True).replace(
                    str(path), "FILE"
                ),
            )
            for path in files
        ]

    before = states()
    checks = Checks()
    summary: dict = {}
    with tempfile.TemporaryDirectory(dir=arguments.work) as scratch:
        snapshot = Path(scratch) / "scan"

        def still_offline() -> object:
            time.sleep(arguments.wait)
            expect(states() == before, f"RECALLED: {before} became {states()}")
            return f"{before[0][0]} blocks for each file"

        def scan() -> object:
            storage("scan", root, "-o", snapshot)
            summary.update(document("summary", snapshot))
            count = summary["maybe_offline"]["files"]
            expect(count == len(files), f"{count} files are shown as maybe offline")
            return still_offline()

        def refuses(*options: str) -> object:
            result = document("duplicates", snapshot, "--min-size", "1", *options)
            expect(result["bytes_read"] == 0, "contents were read")
            count = result["not_read"]["maybe_offline"]["files"]
            expect(count == len(files), f"{count} files were left out")
            return still_offline()

        def recalls() -> object:
            if not arguments.recall:
                raise Skip("use --recall to allow it")
            options = ("--min-size", "1", "--include-offline")
            result = document("duplicates", snapshot, *options)
            expect(result["group_count"] == 1, "the copies were not confirmed")
            expect(states() != before, "the files were read but still seem offline")
            return f"{states()[0][0]} blocks for each file"

        checks.run("scan does not recall", scan)
        if any(entry["result"] == "FAIL" for entry in checks.results):
            checks.finish(None)  # Do not risk more recalls.
        checks.run("duplicates does not recall", refuses)
        checks.run(
            "--include-partial does not recall offline files",
            lambda: refuses("--include-partial"),
        )
        checks.run("--include-offline recalls and compares", recalls)
    checks.finish(summary["scan"]["filesystem_type"])


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    commands = parser.add_subparsers(required=True)
    first = commands.add_parser("basic", help="check with files that are on disk")
    first.add_argument("directory", type=Path, help="directory to create")
    first.set_defaults(run=basic)
    second = commands.add_parser("offline", help="check with released files")
    second.add_argument("files", type=Path, nargs="+", help="identical, released files")
    second.add_argument(
        "--state-command",
        required=True,
        help="command that shows the state of a file, such as 'lfs hsm_state'",
    )
    second.add_argument("--wait", type=float, default=5, help="seconds before checking")
    second.add_argument("--recall", action="store_true", help="also test a recall")
    second.set_defaults(run=offline)
    for command in (first, second):
        command.add_argument("--work", type=Path, help="directory for snapshots")
    arguments = parser.parse_args()
    if shutil.which("mbi-storage") is None:
        sys.exit("mbi-storage is not installed or not in PATH")
    arguments.run(arguments)


if __name__ == "__main__":
    main()
