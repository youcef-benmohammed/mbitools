"""Command-line entry point."""

import argparse
import os
import re
import signal
import sqlite3
import sys
import threading
import time
from collections.abc import Callable, Iterable, Iterator, Mapping, Sequence
from contextlib import closing, contextmanager, suppress
from datetime import UTC, datetime
from io import TextIOWrapper
from itertools import chain
from os.path import samestat
from pathlib import Path
from typing import BinaryIO

from mbitools_storage import __version__
from mbitools_storage.compare import compare
from mbitools_storage.duplicates import find_duplicates
from mbitools_storage.filesystem import detect
from mbitools_storage.findings import (
    DEFAULT_MIN_SIZE,
    DEFAULT_OLDER_THAN_DAYS,
    find,
)
from mbitools_storage.listing import FIND_FORMAT, Listing, ListingError
from mbitools_storage.output import (
    compare_json,
    compare_text,
    compare_tsv,
    duplicates_json,
    duplicates_text,
    duplicates_tsv,
    findings_json,
    findings_text,
    findings_tsv,
    printable,
    summary_json,
    summary_text,
    summary_tsv,
)
from mbitools_storage.records import ROOT_ID, Batch
from mbitools_storage.report import to_html
from mbitools_storage.scanner import Scanner
from mbitools_storage.snapshot import (
    SnapshotError,
    open_snapshot,
    user_name,
    write_snapshot,
)
from mbitools_storage.summary import summarize
from mbitools_storage.view import Paths, View, new_key

EXIT_OK = 0
EXIT_FAILURE = 1
EXIT_INCOMPLETE = 3  # Finished, but some items could not be read.
EXIT_INTERRUPTED = 130
EXIT_TERMINATED = 143

_SUMMARY_FORMATS = {"text": summary_text, "json": summary_json, "tsv": summary_tsv}
_FINDINGS_FORMATS = {"text": findings_text, "json": findings_json, "tsv": findings_tsv}
_DUPLICATES_FORMATS = {
    "text": duplicates_text,
    "json": duplicates_json,
    "tsv": duplicates_tsv,
}
_COMPARE_FORMATS = {"text": compare_text, "json": compare_json, "tsv": compare_tsv}
_SIZE_UNITS = {"": 1, "K": 1024, "M": 1024**2, "G": 1024**3, "T": 1024**4}


class _Terminated(KeyboardInterrupt):
    """The process was asked to stop, for example by a batch system."""


class _UserError(Exception):
    """A problem to report without a traceback."""


_EXPECTED_ERRORS = (
    _UserError,
    SnapshotError,
    ListingError,
    OSError,
    sqlite3.Error,
    OverflowError,
)


def main(argv: Sequence[str] | None = None) -> int:
    """Run the command line and return its exit status."""
    parser = _parser()
    arguments = parser.parse_args(argv)
    if arguments.command is None:
        parser.print_help()
        return EXIT_OK
    run: Callable[[argparse.Namespace], int] = arguments.run
    _prepare_streams(getattr(arguments, "format", "text"))
    try:
        with _termination_reported():
            status = run(arguments)
        sys.stdout.flush()
        return status
    except _Terminated:
        _message("terminated")
        return EXIT_TERMINATED
    except KeyboardInterrupt:
        _message("interrupted")
        return EXIT_INTERRUPTED
    except BrokenPipeError:
        # The reader, such as `head`, has finished. Avoid a second error at exit.
        os.dup2(os.open(os.devnull, os.O_WRONLY), sys.stdout.fileno())
        return EXIT_FAILURE
    except _EXPECTED_ERRORS as error:
        _message(f"error: {_describe(error)}")
        return EXIT_FAILURE


def _describe(error: Exception) -> str:
    if isinstance(error, OSError) and error.strerror:
        if not isinstance(error.filename, str | bytes):
            return error.strerror
        return f"{error.strerror}: {printable(os.fsencode(error.filename))}"
    return str(error)


def _prepare_streams(output_format: str) -> None:
    """Make sure that every name can be printed, whatever the locale."""
    for stream in (sys.stdout, sys.stderr):
        if isinstance(stream, TextIOWrapper):
            stream.reconfigure(errors="backslashreplace")
    if output_format != "text" and isinstance(sys.stdout, TextIOWrapper):
        sys.stdout.reconfigure(encoding="utf-8")


@contextmanager
def _termination_reported() -> Iterator[None]:
    """Turn SIGTERM into an exception, so that the user learns what is incomplete."""

    def stop(number: int, frame: object) -> None:
        raise _Terminated

    if threading.current_thread() is not threading.main_thread():
        yield
        return
    previous = signal.signal(signal.SIGTERM, stop)
    try:
        yield
    finally:
        signal.signal(signal.SIGTERM, previous)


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
        type=_threads,
        default=4,
        help="directories to read at the same time, from 1 to 64 (default: "
        "%(default)s). More can slow shared storage for everyone",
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

    scan.set_defaults(run=_scan)

    privacy = argparse.ArgumentParser(add_help=False, allow_abbrev=False)
    privacy.add_argument(
        "--anonymous",
        action="store_true",
        help="replace path and user names with codes",
    )
    snapshot = argparse.ArgumentParser(
        add_help=False, allow_abbrev=False, parents=[privacy]
    )
    snapshot.add_argument("snapshot", type=Path, help="snapshot to read")
    snapshot.add_argument(
        "--top",
        type=_positive,
        default=20,
        metavar="N",
        help="number of paths to list per section (default: %(default)s)",
    )
    formats = argparse.ArgumentParser(add_help=False, allow_abbrev=False)
    formats.add_argument(
        "--format",
        choices=("text", "json", "tsv"),
        default="text",
        help="default: %(default)s",
    )
    rules = argparse.ArgumentParser(add_help=False, allow_abbrev=False)
    rules.add_argument(
        "--min-size",
        type=_size,
        default=DEFAULT_MIN_SIZE,
        metavar="SIZE",
        help="leave out smaller items, for example 500M or 2G (default: 1M)",
    )
    rules.add_argument(
        "--older-than",
        type=_positive,
        default=DEFAULT_OLDER_THAN_DAYS,
        metavar="DAYS",
        help="age of data suggested for archiving (default: %(default)s)",
    )

    summary = commands.add_parser(
        "summary",
        parents=[snapshot, formats],
        help="show the totals of a snapshot",
        description="Show the totals of a snapshot without reading the scanned tree.",
        allow_abbrev=False,
    )
    summary.set_defaults(run=_summary)
    findings = commands.add_parser(
        "findings",
        parents=[snapshot, formats, rules],
        help="suggest data to review",
        description="Suggest temporary, intermediate, redundant and inactive data to "
        "review. Nothing is changed, and no suggestion means that data is safe to "
        "delete.",
        allow_abbrev=False,
    )
    findings.set_defaults(run=_findings)

    report = commands.add_parser(
        "report",
        parents=[snapshot, rules],
        help="create an HTML report",
        description="Create a self-contained HTML page with the summary and findings.",
        allow_abbrev=False,
    )
    report.add_argument(
        "-o", "--output", type=Path, required=True, help="HTML file to create"
    )
    report.set_defaults(run=_report)

    duplicates = commands.add_parser(
        "duplicates",
        parents=[snapshot, formats],
        help="confirm duplicate files by reading them",
        description="Compare the contents of files that have the same size. This READS "
        "FILES, which can take long and load shared storage. Files that may be on tape "
        "or other slow storage are not read, unless you ask for it.",
        allow_abbrev=False,
    )
    duplicates.add_argument(
        "--min-size",
        type=_size,
        default=DEFAULT_MIN_SIZE,
        metavar="SIZE",
        help="ignore smaller files (default: 1M)",
    )
    duplicates.add_argument(
        "--max-read-rate",
        type=_read_rate,
        metavar="SIZE",
        help="limit on bytes read per second, for example 100M",
    )
    duplicates.add_argument(
        "--include-partial",
        action="store_true",
        help="also read files that use less space than their size. This is normal for "
        "sparse and compressed files, but reading others MAY RECALL THEM FROM TAPE",
    )
    duplicates.add_argument(
        "--include-offline",
        action="store_true",
        help="also read files that seem to be offline, which CAN RECALL THEM FROM "
        "TAPE. Ask your storage administrators first. Includes --include-partial",
    )
    duplicates.set_defaults(run=_duplicates)

    comparison = commands.add_parser(
        "compare",
        parents=[privacy, formats],
        help="show what changed between two snapshots",
        description="Show which directories grew or shrank between two snapshots of "
        "the same directory.",
        allow_abbrev=False,
    )
    comparison.add_argument("before", type=Path, help="older snapshot")
    comparison.add_argument("after", type=Path, help="newer snapshot")
    comparison.add_argument(
        "--depth",
        type=_positive,
        default=3,
        help="directory levels to compare (default: %(default)s)",
    )
    comparison.add_argument(
        "--top",
        type=_positive,
        default=20,
        metavar="N",
        help="number of directories to list (default: %(default)s)",
    )
    comparison.set_defaults(run=_compare)

    importer = commands.add_parser(
        "import",
        help="create a snapshot from a list made by GNU find",
        description="Create a snapshot from a list, for example one made by an\n"
        "administrator with this command and an absolute path:\n\n"
        f"  find /data/project -xdev -printf '{FIND_FORMAT}' > project.list",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        allow_abbrev=False,
    )
    importer.add_argument("list", help="list to read, or - for standard input")
    importer.add_argument(
        "-o", "--output", type=Path, required=True, help="snapshot to create"
    )
    importer.set_defaults(run=_import)
    return parser


def _size(text: str) -> int:
    match = re.fullmatch(r"(\d+)([KMGT]?)", text.upper())
    if not match:
        raise argparse.ArgumentTypeError("must be a size such as 500M or 2G")
    value = int(match[1]) * _SIZE_UNITS[match[2]]
    if value >= 2**63:
        raise argparse.ArgumentTypeError("is too large")
    return value


def _positive(text: str) -> int:
    try:
        value = int(text)
    except ValueError:
        value = 0
    if value < 1:
        raise argparse.ArgumentTypeError("must be a whole number greater than 0")
    if value > 10**9:
        raise argparse.ArgumentTypeError("must be at most 1000000000")
    return value


def _threads(text: str) -> int:
    value = _positive(text)
    if value > 64:
        raise argparse.ArgumentTypeError("must be at most 64")
    return value


def _read_rate(text: str) -> int:
    value = _size(text)
    if value < 1024:
        raise argparse.ArgumentTypeError("must be at least 1K")
    return value


def _message(text: str) -> None:
    print(f"mbi-storage: {text}", file=sys.stderr)


def _new_file(output: Path, root: Path) -> Path:
    """Return the full path of a file to create, which must be outside ``root``."""
    output = output.parent.resolve(strict=True) / output.name
    inside = output.is_relative_to(root)
    # The root of a snapshot may be missing here, or not accessible to this user.
    with suppress(OSError):
        identity = root.stat()
        # Compare identities as well as names, to recognise bind mounts.
        inside |= any(samestat(parent.stat(), identity) for parent in output.parents)
        # Other filesystems below the root are not scanned, so they can be used.
        inside &= output.parent.stat().st_dev == identity.st_dev
    if inside:
        raise _UserError(
            "the output must be outside the scanned directory, or on another filesystem"
        )
    return output


def _scan(arguments: argparse.Namespace) -> int:
    root = arguments.root.resolve(strict=True)
    if not root.is_dir():
        raise _UserError(f"not a directory: {printable(os.fsencode(root))}")
    output = _new_file(arguments.output, root)
    root_bytes = os.fsencode(root)
    filesystem = detect(root_bytes)
    scanner = Scanner(
        root_bytes,
        filesystem,
        threads=arguments.threads,
        max_rate=arguments.max_rate,
        exclude=arguments.exclude,
    )
    metadata = {
        "tool_version": __version__,
        "source": "scan",
        "root": printable(root_bytes),
        "started_at": _now(),
        "filesystem_type": filesystem.type,
        "mount_options": filesystem.options,
        "threads": arguments.threads,
        "max_rate": arguments.max_rate,
        "exclude": arguments.exclude,
    }
    return _record(output, scanner, metadata)


def _import(arguments: argparse.Namespace) -> int:
    if arguments.list == "-":
        return _import_stream(sys.stdin.buffer, _now(), arguments.output)
    with Path(arguments.list).open("rb") as stream:
        modified = os.fstat(stream.fileno()).st_mtime
        started = datetime.fromtimestamp(modified, UTC).isoformat(timespec="seconds")
        return _import_stream(stream, started, arguments.output)


def _import_stream(stream: BinaryIO, started: str, output: Path) -> int:
    listing = Listing(stream)
    batches = iter(listing)
    first = next(batches)  # The root is known from here on.
    output = _new_file(output, Path(os.fsdecode(listing.root)))
    metadata: dict[str, object] = {
        "tool_version": __version__,
        "source": "list",
        "root": printable(listing.root),
        "started_at": started,
        "filesystem_type": None,
        "exclude": [],
    }
    return _record(
        output,
        chain([first], batches),
        {**metadata, "finished_at": started},
        listing.owners.get,
    )


def _exists(output: Path) -> _UserError:
    path = printable(os.fsencode(output))
    return _UserError(f"the output already exists and is never replaced: {path}")


def _record(
    output: Path,
    source: Iterable[Batch],
    metadata: Mapping[str, object],
    owner_name: Callable[[int], str | None] = user_name,
) -> int:
    progress = _Progress(source)
    try:
        write_snapshot(
            output, progress, lambda: {"finished_at": _now(), **metadata}, owner_name
        )
    except FileExistsError:
        raise _exists(output) from None
    except BaseException:
        if output.exists():
            _message(
                "the snapshot is incomplete and cannot be used: remove it before you "
                "try again"
            )
        raise
    _message(f"recorded {progress.entries:,} entries")
    if progress.errors:
        _message(f"{progress.errors:,} items could not be read; totals are incomplete")
        return EXIT_INCOMPLETE
    return EXIT_OK


@contextmanager
def _view(arguments: argparse.Namespace) -> Iterator[View]:
    with closing(open_snapshot(arguments.snapshot)) as db:
        yield View(db, anonymous=arguments.anonymous)


def _summary(arguments: argparse.Namespace) -> int:
    with _view(arguments) as view:
        summary = summarize(view, arguments.top)
    print(_SUMMARY_FORMATS[arguments.format](summary))
    return EXIT_OK


def _findings(arguments: argparse.Namespace) -> int:
    with _view(arguments) as view:
        findings = find(
            view,
            top=arguments.top,
            min_size=arguments.min_size,
            older_than_days=arguments.older_than,
        )
    print(_FINDINGS_FORMATS[arguments.format](findings))
    return EXIT_OK


def _report(arguments: argparse.Namespace) -> int:
    with _view(arguments) as view:
        root = os.fsdecode(Paths(view.db).directory(ROOT_ID))
        output = _new_file(arguments.output, Path(root))
        page = to_html(
            view.paths.directory(ROOT_ID),
            summarize(view, arguments.top),
            find(
                view,
                top=arguments.top,
                min_size=arguments.min_size,
                older_than_days=arguments.older_than,
            ),
        )
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_CLOEXEC
    try:
        descriptor = os.open(output, flags, 0o600)
    except FileExistsError:
        raise _exists(output) from None
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8") as file:
            file.write(page)
    except BaseException:
        _message("the report is incomplete: remove it before you try again")
        raise
    return EXIT_OK


def _duplicates(arguments: argparse.Namespace) -> int:
    with _view(arguments) as view:
        result = find_duplicates(
            view,
            top=arguments.top,
            min_size=arguments.min_size,
            max_bytes_per_second=arguments.max_read_rate,
            include_partial=arguments.include_partial,
            include_offline=arguments.include_offline,
        )
    print(_DUPLICATES_FORMATS[arguments.format](result))
    incomplete = result.skipped_count or result.recall_suspected
    return EXIT_INCOMPLETE if incomplete else EXIT_OK


def _compare(arguments: argparse.Namespace) -> int:
    with (
        closing(open_snapshot(arguments.before)) as before,
        closing(open_snapshot(arguments.after)) as after,
    ):
        key = new_key()  # The same name needs the same code in both snapshots.
        result = compare(
            View(before, anonymous=arguments.anonymous, key=key),
            View(after, anonymous=arguments.anonymous, key=key),
            depth=arguments.depth,
            top=arguments.top,
        )
    if arguments.format == "tsv":  # Its rows have no place for them.
        for warning in result.warnings:
            _message(f"warning: {warning}")
    print(_COMPARE_FORMATS[arguments.format](result))
    return EXIT_OK


def _now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


_LOG_INTERVAL = 60.0  # Seconds.


class _Progress:
    """Pass batches through while counting them."""

    def __init__(self, source: Iterable[Batch]) -> None:
        self._source = source
        self.entries = 0
        self.errors = 0

    def __iter__(self) -> Iterator[Batch]:
        interactive = sys.stderr.isatty()
        # A log file, such as that of a batch job, needs fewer lines.
        interval = 1 if interactive else _LOG_INTERVAL
        shown = time.monotonic()
        for batch in self._source:
            self.entries += len(batch.directories) + len(batch.files)
            self.errors += sum(o.reason == "error" for o in batch.omissions)
            if time.monotonic() - shown >= interval:
                shown = time.monotonic()
                text = f"{self.entries:,} entries"
                if interactive:
                    print(f"\r{text}", end="", file=sys.stderr, flush=True)
                else:
                    _message(f"{text} so far")
            yield batch
        if interactive:
            print("\r", end="", file=sys.stderr)
