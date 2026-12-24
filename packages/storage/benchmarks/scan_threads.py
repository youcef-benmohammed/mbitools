"""Measure how the number of threads changes the speed of `mbi-storage scan`.

Create synthetic trees on one computer, then scan them on another that has never
read them. Every scan reads a different tree, so no result benefits from metadata
that an earlier scan left in the client's cache. See docs/storage/performance.md.
"""

import argparse
import json
import os
import platform
import random
import shutil
import statistics
import subprocess
import sys
import tempfile
import time
from pathlib import Path

DESCRIPTION = "benchmark.json"


def create(arguments: argparse.Namespace) -> None:
    """Create identical trees in a new directory."""
    root: Path = arguments.directory
    root.mkdir()
    content = b"x" * 4096
    for tree in range(arguments.trees):
        for directory in range(arguments.directories):
            path = root / f"tree{tree:03}" / f"{directory // 100:03}" / f"{directory}"
            path.mkdir(parents=True)
            for file in range(arguments.files):
                (path / f"file{file}.txt").write_bytes(content)
        print(f"created tree {tree + 1} of {arguments.trees}", file=sys.stderr)
    description = {
        "trees": arguments.trees,
        "directories": arguments.directories,
        "files": arguments.files,
        "created_on": platform.node(),
    }
    (root / DESCRIPTION).write_text(json.dumps(description), encoding="utf-8")


def run(arguments: argparse.Namespace) -> None:
    """Scan one unused tree for each measurement, in random order."""
    root: Path = arguments.directory
    description = json.loads((root / DESCRIPTION).read_text(encoding="utf-8"))
    command = shutil.which("mbi-storage")
    if command is None:
        sys.exit("mbi-storage is not installed or not in PATH")
    # Every number of threads is used once per round, so that slow changes in the
    # load of the storage affect all of them.
    order = random.Random(arguments.seed)  # noqa: S311
    plan = [
        threads
        for _ in range(arguments.repeats)
        for threads in order.sample(arguments.threads, len(arguments.threads))
    ]
    first = arguments.first_tree
    if first + len(plan) > description["trees"]:
        sys.exit(f"{len(plan)} unused trees are needed: create more trees")
    if description["created_on"] == platform.node():
        print(
            "WARNING: the trees were created on this computer, so its cache can make "
            "scans look faster than they are",
            file=sys.stderr,
        )
    seconds: dict[int, list[float]] = {threads: [] for threads in arguments.threads}
    filesystem = None
    with tempfile.TemporaryDirectory() as scratch:
        for number, threads in enumerate(plan):
            tree = root / f"tree{first + number:03}"
            snapshot = Path(scratch) / f"{number}.sqlite"
            start = time.perf_counter()
            subprocess.run(  # noqa: S603
                [command, "scan", tree, "-o", snapshot, "--threads", str(threads)],
                check=True,
                stderr=subprocess.DEVNULL,
            )
            seconds[threads].append(time.perf_counter() - start)
            print(f"{threads} threads: {seconds[threads][-1]:.2f} s", file=sys.stderr)
            summary = subprocess.run(  # noqa: S603
                [command, "summary", snapshot, "--format", "json"],
                check=True,
                capture_output=True,
            )
            result = json.loads(summary.stdout)
            filesystem = result["scan"]["filesystem_type"]
            expected = description["directories"] * description["files"]
            if result["total"]["files"] != expected:
                sys.exit(f"tree {tree.name} does not hold {expected} files")
    # This leaves out paths, computer names and user names, so it can be shared.
    report = {
        "filesystem": filesystem,
        "files_per_tree": expected,
        "directories_per_tree": description["directories"],
        "created_on_this_computer": description["created_on"] == platform.node(),
        "cpus": len(os.sched_getaffinity(0)),
        "kernel": platform.release(),
        "python": platform.python_version(),
        "version": subprocess.run(  # noqa: S603
            [command, "--version"], check=True, capture_output=True, text=True
        ).stdout.strip(),
        "seed": arguments.seed,
        "results": [
            {
                "threads": threads,
                "median_files_per_second": round(expected / statistics.median(times)),
                "seconds": [round(value, 3) for value in times],
            }
            for threads, times in seconds.items()
        ],
    }
    print(json.dumps(report, indent=2))


def _threads(text: str) -> list[int]:
    values = sorted({int(value) for value in text.split(",")})
    if values[0] < 1:
        raise ValueError
    return values


def main() -> None:
    """Run the command line."""
    parser = argparse.ArgumentParser(description="Benchmark mbi-storage scan.")
    commands = parser.add_subparsers(required=True)
    creator = commands.add_parser("create", help="create synthetic trees")
    creator.add_argument("directory", type=Path, help="directory to create")
    creator.add_argument("--trees", type=int, default=12)
    creator.add_argument("--directories", type=int, default=500, help="per tree")
    creator.add_argument("--files", type=int, default=20, help="per directory")
    creator.set_defaults(run=create)
    runner = commands.add_parser("run", help="scan the trees and print JSON")
    runner.add_argument("directory", type=Path, help="directory made by 'create'")
    runner.add_argument("--threads", type=_threads, default=[1, 2, 4, 8])
    runner.add_argument("--repeats", type=int, default=3)
    runner.add_argument("--first-tree", type=int, default=0, help="first unused tree")
    runner.add_argument("--seed", type=int, default=0, help="seed of the order")
    runner.set_defaults(run=run)
    arguments = parser.parse_args()
    arguments.run(arguments)


if __name__ == "__main__":
    main()
