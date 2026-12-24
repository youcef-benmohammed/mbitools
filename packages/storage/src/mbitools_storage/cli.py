"""Command-line entry point."""

import argparse
import os
import sqlite3
import sys
import time
from collections.abc import Iterable, Iterator, Sequence
from datetime import UTC, datetime
from pathlib import Path

from mbitools_storage import __version__
from mbitools_storage.filesystem import detect
from mbitools_storage.output import printable, to_json, to_text, to_tsv
from mbitools_storage.records import Batch
from mbitools_storage.scanner import Scanner
from mbitools_storage.snapshot import SnapshotError, open_snapshot, write_snapshot
from mbitools_storage.summary import summarize

EXIT_OK = 0
EXIT_FAILURE = 1
EXIT_INCOMPLETE = 3  # Finished, but some items could not be read.
EXIT_INTERRUPTED = 130

_FORMATS = {"text": to_text, "json": to_json, "tsv": to_tsv}


class _UserError(Exception):
    """A problem to report without a traceback."""


def main(argv: Sequence[str] | None = None) -> int:
    """Run the command line and return its exit status."""
    parser = _parser()
    arguments = parser.parse_args(argv)
    if arguments.command is None:
        parser.print_help()
        return EXIT_OK
    try:
        status = (
            _scan(arguments) if arguments.command == "scan" else _summary(arguments)
        )
        sys.stdout.flush()
        return status
    except KeyboardInterrupt:
        _message("interrupted")
        return EXIT_INTERRUPTED
    except BrokenPipeError:
        # The reader, such as `head`, has finished. Avoid a second error at exit.
        os.dup2(os.open(os.devnull, os.O_WRONLY), sys.stdout.fileno())
        return EXIT_FAILURE
    except (_UserError, SnapshotError, OSError, sqlite3.Error, OverflowError) as error:
        _message(f"error: {error}")
        return EXIT_FAILURE


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="mbi-storage",
        description="Read-only analysis of scientific and HPC storage.",
        allow_abbrev=False,
    )
    parser.add_argument(
        "--version", action="version", version=f"%(prog)s {__version__}"
    )
    commands = parser.add_subparsers(dest="command", title="commands")

    scan = commands.add_parser(
        "scan",
        help="record the metadata of a directory tree in a snapshot",
        description="Record the metadata of a directory tree in a new snapshot. File "
        "contents are never read, and other filesystems are not entered.",
        allow_abbrev=False,
    )
    scan.add_argument("root", type=Path, help="directory to scan")
    scan.add_argument(
        "-o",
        "--output",
        type=Path,
        required=True,
        help="snapshot to create, outside the scanned directory",
    )
    scan.add_argument(
        "--threads",
        type=_positive,
        default=4,
        help="directories to read at the same time (default: %(default)s)",
    )
    scan.add_argument(
        "--max-rate",
        type=_positive,
        metavar="N",
        help="limit on metadata operations per second, to protect shared storage",
    )
    scan.add_argument(
        "--exclude",
        action="append",
        default=[],
        metavar="PATTERN",
        help="skip files and directories whose name matches, such as '.snapshot*' "
        "(can be repeated)",
    )

    summary = commands.add_parser(
        "summary",
        help="show the totals of a snapshot",
        description="Show the totals of a snapshot without reading the scanned tree.",
        allow_abbrev=False,
    )
    summary.add_argument("snapshot", type=Path, help="snapshot created by 'scan'")
    summary.add_argument(
        "--format", choices=_FORMATS, default="text", help="default: %(default)s"
    )
    summary.add_argument(
        "--top",
        type=_positive,
        default=20,
        metavar="N",
        help="number of paths to list per section (default: %(default)s)",
    )
    return parser


def _positive(text: str) -> int:
    try:
        value = int(text)
    except ValueError:
        value = 0
    if value < 1:
        raise argparse.ArgumentTypeError("must be a whole number greater than 0")
    return value


def _message(text: str) -> None:
    print(f"mbi-storage: {text}", file=sys.stderr)


def _scan(arguments: argparse.Namespace) -> int:
    root = arguments.root.resolve(strict=True)
    if not root.is_dir():
        raise _UserError(f"not a directory: {printable(os.fsencode(root))}")
    output = arguments.output.parent.resolve(strict=True) / arguments.output.name
    # Compare identities as well as names, to recognise bind mounts.
    if any(parent.samefile(root) for parent in output.parents):
        raise _UserError("the snapshot must be outside the scanned directory")

    root_bytes = os.fsencode(root)
    filesystem = detect(root_bytes)
    scanner = Scanner(
        root_bytes,
        filesystem,
        threads=arguments.threads,
        max_rate=arguments.max_rate,
        exclude=arguments.exclude,
    )
    progress = _Progress(scanner)
    metadata = {
        "tool_version": __version__,
        "root": printable(root_bytes),
        "started_at": _now(),
        "filesystem_type": filesystem.type,
        "mount_options": filesystem.options,
        "threads": arguments.threads,
        "max_rate": arguments.max_rate,
        "exclude": arguments.exclude,
    }
    try:
        write_snapshot(output, progress, lambda: {**metadata, "finished_at": _now()})
    except FileExistsError:
        raise _UserError("the snapshot already exists and is never replaced") from None
    except BaseException:
        if output.exists():
            _message("the snapshot is incomplete and cannot be used")
        raise
    _message(f"recorded {progress.entries:,} entries")
    if progress.errors:
        _message(f"{progress.errors:,} items could not be read; totals are incomplete")
        return EXIT_INCOMPLETE
    return EXIT_OK


def _summary(arguments: argparse.Namespace) -> int:
    db = open_snapshot(arguments.snapshot)
    try:
        text = _FORMATS[arguments.format](summarize(db, arguments.top))
    finally:
        db.close()
    print(text)
    return EXIT_OK


def _now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


class _Progress:
    """Pass batches through while counting them."""

    def __init__(self, source: Iterable[Batch]) -> None:
        self._source = source
        self.entries = 0
        self.errors = 0

    def __iter__(self) -> Iterator[Batch]:
        interactive = sys.stderr.isatty()
        shown = time.monotonic()
        for batch in self._source:
            self.entries += len(batch.directories) + len(batch.files)
            self.errors += sum(o.reason == "error" for o in batch.omissions)
            if interactive and time.monotonic() - shown >= 1:
                shown = time.monotonic()
                print(
                    f"\r{self.entries:,} entries", end="", file=sys.stderr, flush=True
                )
            yield batch
        if interactive:
            print("\r", end="", file=sys.stderr)
