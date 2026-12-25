"""Command-line entry point."""

import argparse
import os
import signal
import sys
import tempfile
import time
from collections.abc import Callable, Iterator, Sequence
from contextlib import contextmanager
from dataclasses import asdict
from io import TextIOWrapper
from pathlib import Path
from typing import Any

from mbitools_monitor import __version__
from mbitools_monitor.analysis import Finding, analyse
from mbitools_monitor.collect import Collector
from mbitools_monitor.config import DEFAULT_DIRECTORY, Config, ConfigError, load
from mbitools_monitor.history import History, HistoryError
from mbitools_monitor.model import Job, Snapshot
from mbitools_monitor.output import (
    FINDING_COLUMNS,
    WORKFLOW_COLUMNS,
    clean,
    comparison_text,
    findings_text,
    history_text,
    jobs_csv,
    jobs_text,
    runs_text,
    summary_text,
    to_csv,
    to_json,
    transitions_text,
    workflows_text,
)
from mbitools_monitor.report import (
    MAX_JOBS,
    document,
    job_record,
    to_html,
    workflow_record,
)
from mbitools_monitor.slurm import CONFIGURATION

EXIT_OK = 0
EXIT_FAILURE = 1
EXIT_INCOMPLETE = 3  # Finished, but some information could not be read.
EXIT_INTERRUPTED = 130
EXIT_TERMINATED = 143

DASHBOARD = "dashboard.html"
MIN_INTERVAL = 30  # Seconds. Slurm's controller serves everybody.
DEFAULT_INTERVAL = 120


class _Terminated(KeyboardInterrupt):
    """The process was asked to stop, for example by a batch system."""


class _UserError(Exception):
    """A problem to report without a traceback."""


def main(argv: Sequence[str] | None = None) -> int:
    """Run the command line and return its exit status."""
    arguments = _parser().parse_args(argv)
    run: Callable[[argparse.Namespace], int] = arguments.run
    for stream in (sys.stdout, sys.stderr):
        if isinstance(stream, TextIOWrapper):
            stream.reconfigure(errors="backslashreplace")
    if getattr(arguments, "format", "text") != "text" and isinstance(
        sys.stdout, TextIOWrapper
    ):
        sys.stdout.reconfigure(encoding="utf-8")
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
    except (_UserError, ConfigError, HistoryError) as error:
        _message(f"error: {error}")
        return EXIT_FAILURE
    except OSError as error:
        name = f": {error.filename}" if error.filename else ""
        _message(f"error: {error.strerror or error}{name}")
        return EXIT_FAILURE


@contextmanager
def _termination_reported() -> Iterator[None]:
    def stop(*_: object) -> None:
        raise _Terminated

    try:
        previous = signal.signal(signal.SIGTERM, stop)
    except ValueError:  # Not in the main thread.
        yield
        return
    try:
        yield
    finally:
        signal.signal(signal.SIGTERM, previous)


def _message(text: str) -> None:
    print(f"mbi-monitor: {clean(text)}", file=sys.stderr, flush=True)


def _parser() -> argparse.ArgumentParser:
    common = argparse.ArgumentParser(add_help=False)
    group = common.add_argument_group("common options")
    group.add_argument(
        "--directory",
        type=Path,
        # SUPPRESS keeps a value that was given before the command.
        default=argparse.SUPPRESS,
        metavar="DIR",
        help=f"where Monitor keeps its files (default: ~/{DEFAULT_DIRECTORY})",
    )
    group.add_argument(
        "--days",
        type=_number(1, 366),
        default=argparse.SUPPRESS,
        metavar="N",
        help="days of job history to ask Slurm for (default: 7)",
    )
    group.add_argument(
        "--workflows",
        type=Path,
        action="append",
        default=argparse.SUPPRESS,
        metavar="DIR",
        help="also look for workflows in this directory (can be repeated)",
    )
    group.add_argument(
        "--timeout",
        type=_number(1, 600),
        default=argparse.SUPPRESS,
        metavar="SECONDS",
        help="longest wait for one Slurm command (default: 60)",
    )
    group.add_argument(
        "--no-history",
        action="store_true",
        default=argparse.SUPPRESS,
        help="do not read or write the history",
    )
    parser = argparse.ArgumentParser(
        prog="mbi-monitor",
        parents=[common],
        description="Monitor your Slurm jobs and workflows. Without a command, collect "
        "everything and make the dashboard. Nothing is ever submitted, changed or "
        "cancelled.",
    )
    parser.add_argument(
        "--version", action="version", version=f"%(prog)s {__version__}"
    )
    _dashboard_options(parser)
    parser.set_defaults(run=_dashboard)
    commands = parser.add_subparsers(title="commands", metavar="COMMAND")

    def command(
        name: str, text: str, run: Callable[[argparse.Namespace], int]
    ) -> argparse.ArgumentParser:
        added = commands.add_parser(
            name, help=text, description=f"{text}.", parents=[common]
        )
        added.set_defaults(run=run)
        return added

    scan = command("scan", "Collect and save, without making the dashboard", _scan)
    scan.add_argument("--format", choices=("text", "json"), default="text")
    report = command(
        "report", "Make the dashboard from the last collection, without Slurm", _report
    )
    report.add_argument("-o", "--output", type=Path, metavar="FILE")
    jobs = command("jobs", "List your jobs", _jobs)
    jobs.add_argument(
        "--state",
        choices=("pending", "running", "completed", "failed", "cancelled", "unknown"),
    )
    jobs.add_argument("--name", metavar="TEXT", help="only names or rules with TEXT")
    jobs.add_argument("--partition", metavar="NAME")
    workflows = command("workflows", "Show Snakemake and Nextflow runs", _workflows)
    diagnose = command("diagnose", "Explain problems and suggest what to do", _diagnose)
    diagnose.add_argument("job", nargs="?", metavar="JOB", help="only this job")
    history = command("history", "Show what was saved before", _history)
    history.add_argument("--job", metavar="JOB", help="changes of state of one job")
    history.add_argument("--runs", action="store_true", help="list workflow runs")
    history.add_argument(
        "--compare",
        nargs=2,
        type=_number(1, 10_000),
        metavar=("RUN", "RUN"),
        help="compare two runs, by their numbers in --runs",
    )
    for added in (jobs, workflows, diagnose, history):
        formats = ("text", "json") if added is history else ("text", "json", "csv")
        added.add_argument("--format", choices=formats, default="text")
        added.add_argument(
            "--top", type=_number(1, 1_000_000), default=50, help="default: 50"
        )
    for added in (jobs, workflows, diagnose):
        added.add_argument(
            "--saved",
            action="store_true",
            help="use the last collection, without asking Slurm",
        )
    return parser


def _dashboard_options(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "-o", "--output", type=Path, metavar="FILE", help="where to write the dashboard"
    )
    parser.add_argument(
        "--watch",
        type=_number(MIN_INTERVAL, 86400),
        nargs="?",
        const=DEFAULT_INTERVAL,
        metavar="SECONDS",
        help="repeat until you press Ctrl+C "
        f"(default: every {DEFAULT_INTERVAL} s, minimum: {MIN_INTERVAL})",
    )


def _number(least: int, most: int) -> Callable[[str], int]:
    def number(text: str) -> int:
        if text.isascii() and text.isdigit() and least <= int(text) <= most:
            return int(text)
        raise argparse.ArgumentTypeError(f"must be from {least} to {most}")

    return number


class _Session:
    """The files and settings of one run."""

    def __init__(self, arguments: argparse.Namespace) -> None:
        default = Path.home() / DEFAULT_DIRECTORY
        self.directory: Path = getattr(arguments, "directory", default).expanduser()
        self.config: Config = load(self.directory / "config.toml")
        for name in ("days", "timeout"):
            if hasattr(arguments, name):
                setattr(self.config, name, getattr(arguments, name))
        for path in getattr(arguments, "workflows", None) or []:
            self.config.workflows.append(path.expanduser())
        self.uses_history = not getattr(arguments, "no_history", False)
        self.history = History(self.directory / "history.sqlite")
        self._collector: Collector | None = None

    def collect(self) -> Snapshot:
        if self._collector is None:
            history = self.history if self.uses_history else None
            self._collector = Collector(self.config, history)
        if self.uses_history:
            self.directory.mkdir(mode=0o700, parents=True, exist_ok=True)
        snapshot = self._collector.collect()
        # The configuration alone, which is kept between collections, shows nothing.
        sources = [c for c in snapshot.capabilities if c.name != CONFIGURATION]
        if not any(c.available for c in sources):
            details = "; ".join(c.detail for c in snapshot.capabilities[:2])
            raise _UserError(
                f"no job system or workflow was found here ({details}). Run Monitor on "
                "a login node of your cluster, or name a workflow with --workflows"
            )
        self._collector.save(snapshot)
        return snapshot

    def snapshot(self, arguments: argparse.Namespace) -> Snapshot:
        return self.history.latest() if arguments.saved else self.collect()

    def analyse(self, snapshot: Snapshot) -> list[Finding]:
        return analyse(snapshot, self.config.thresholds)

    def write_dashboard(
        self, snapshot: Snapshot, output: Path | None, refresh: int | None = None
    ) -> Path:
        content = document(
            snapshot, self.analyse(snapshot), most=MAX_JOBS, **self._past(snapshot)
        )
        target = output or self.directory / DASHBOARD
        if output is None:
            self.directory.mkdir(mode=0o700, parents=True, exist_ok=True)
        _write(target, to_html(content, refresh=refresh))
        return target

    def _past(self, snapshot: Snapshot) -> dict[str, Any]:
        if not self.uses_history:
            return {}
        try:
            return {
                "snapshots": self.history.snapshots(500),
                "transitions": self.history.transitions(200),
                "runs": self.history.runs(200),
            }
        except HistoryError as error:
            text = f"History: {error}"
            if text not in snapshot.warnings:
                snapshot.warnings.append(text)
            return {}


def _write(target: Path, text: str) -> None:
    """Replace the dashboard in one step, so that a browser never sees half of it."""
    if target.is_dir():
        raise _UserError(f"{target} is a directory")
    if target.exists() and not _is_dashboard(target):
        raise _UserError(f"{target} exists and is not a dashboard: choose another name")
    # The page holds job names and paths, so only the user can read it (mode 600).
    descriptor, name = tempfile.mkstemp(prefix=".mbi-monitor-", dir=target.parent)
    temporary = Path(name)
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8") as file:
            file.write(text)
        temporary.replace(target)
    except BaseException:
        temporary.unlink(missing_ok=True)
        raise


def _is_dashboard(path: Path) -> bool:
    with path.open("rb") as file:
        return b"<title>MBITools Monitor</title>" in file.read(8192)


def _status(snapshot: Snapshot) -> int:
    return EXIT_OK if snapshot.complete else EXIT_INCOMPLETE


def _dashboard(arguments: argparse.Namespace) -> int:
    session = _Session(arguments)
    interval: int | None = arguments.watch
    started = False
    while True:
        try:
            snapshot = session.collect()
        except _UserError as error:
            if interval is None or not started:
                raise
            # It worked before, so Slurm is probably only restarting.
            _message(f"{error}. Next try in {interval} s")
            time.sleep(interval)
            continue
        started = True
        target = session.write_dashboard(snapshot, arguments.output, interval)
        print(summary_text(snapshot, session.analyse(snapshot)))
        print(f"Dashboard:  {clean(target.absolute())}", flush=True)
        if interval is None:
            return _status(snapshot)
        print(f"Next update in {interval} s. Press Ctrl+C to stop.\n", flush=True)
        time.sleep(interval)


def _scan(arguments: argparse.Namespace) -> int:
    session = _Session(arguments)
    snapshot = session.collect()
    findings = session.analyse(snapshot)
    if arguments.format == "json":
        print(to_json(document(snapshot, findings)))
    else:
        print(summary_text(snapshot, findings))
    return _finish(snapshot, arguments)


def _report(arguments: argparse.Namespace) -> int:
    session = _Session(arguments)
    snapshot = session.history.latest()
    target = session.write_dashboard(snapshot, arguments.output)
    print(f"Dashboard:  {clean(target.absolute())}")
    return EXIT_OK


def _jobs(arguments: argparse.Namespace) -> int:
    snapshot = _Session(arguments).snapshot(arguments)
    word = (arguments.name or "").lower()

    def wanted(job: Job) -> bool:
        return (
            (arguments.state is None or job.group == arguments.state)
            and (arguments.partition is None or job.partition == arguments.partition)
            and (not word or word in f"{job.name}\n{job.stage}".lower())
        )

    jobs = [job for job in snapshot.jobs if wanted(job)]
    if arguments.format == "json":
        print(to_json([job_record(job, snapshot.usage_note) for job in jobs]))
    elif arguments.format == "csv":
        print(jobs_csv(snapshot, jobs))
    else:
        print(jobs_text(snapshot, jobs, arguments.top))
    return _finish(snapshot, arguments)


def _workflows(arguments: argparse.Namespace) -> int:
    snapshot = _Session(arguments).snapshot(arguments)
    if arguments.format == "json":
        most = sys.maxsize
        print(to_json([workflow_record(r, most=most) for r in snapshot.workflows]))
    elif arguments.format == "csv":
        print(to_csv(WORKFLOW_COLUMNS, map(asdict, snapshot.workflows)))
    else:
        print(workflows_text(snapshot, arguments.top))
    return _finish(snapshot, arguments)


def _diagnose(arguments: argparse.Namespace) -> int:
    session = _Session(arguments)
    snapshot = session.snapshot(arguments)
    if arguments.job:
        jobs = [j for j in snapshot.jobs if arguments.job in (j.id, j.raw_id)]
        if not jobs:
            raise _UserError(
                f"job {arguments.job} is not among your jobs of the last "
                f"{snapshot.days} days"
            )
        snapshot.jobs, snapshot.workflows = jobs, []
    findings = session.analyse(snapshot)
    if arguments.format == "json":
        print(to_json([asdict(finding) for finding in findings]))
    elif arguments.format == "csv":
        print(to_csv(FINDING_COLUMNS, map(asdict, findings)))
    else:
        if arguments.job:
            print(jobs_text(snapshot, snapshot.jobs, 10), end="\n\n")
        print(findings_text(snapshot, findings, arguments.top))
    return _finish(snapshot, arguments)


def _finish(snapshot: Snapshot, arguments: argparse.Namespace) -> int:
    if arguments.format != "text":  # Its readers would not see them.
        for warning in snapshot.warnings:
            _message(f"warning: {warning}")
    return _status(snapshot)


def _history(arguments: argparse.Namespace) -> int:
    history = _Session(arguments).history
    as_json = arguments.format == "json"
    if arguments.compare:
        runs = history.runs(max(arguments.compare))
        if len(runs) < max(arguments.compare):
            raise _UserError(f"there are only {len(runs)} saved runs")
        chosen = [runs[number - 1] for number in arguments.compare]
        print(to_json(chosen) if as_json else comparison_text(chosen[0], chosen[1]))
    elif arguments.runs:
        runs = history.runs(arguments.top)
        print(to_json(runs) if as_json else runs_text(runs))
    elif arguments.job:
        found = history.transitions(arguments.top, arguments.job)
        items = [asdict(item) for item in found]
        print(to_json(items) if as_json else transitions_text(found))
    else:
        snapshots = history.snapshots(arguments.top)
        changes = history.transitions(arguments.top)
        if as_json:
            content = {
                "snapshots": [asdict(item) for item in snapshots],
                "transitions": [asdict(item) for item in changes],
            }
            print(to_json(content))
        else:
            print(history_text(snapshots, changes))
    return EXIT_OK
