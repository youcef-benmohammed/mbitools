"""Find workflows without searching the filesystem.

Candidates are the directories that the user names, the current directory, those of the
user's Slurm jobs, and those of the user's running workflow engines. Only these and
their parents are looked at.
"""

import os
import time
from collections.abc import Iterable
from copy import deepcopy
from dataclasses import dataclass, field
from pathlib import Path

from mbitools_monitor import nextflow, snakemake
from mbitools_monitor.files import NotOwn, NotReadable
from mbitools_monitor.model import Job, Task, WorkflowRun

MAX_DIRECTORIES = 500
MAX_PARENTS = 6
_RECENT = 600  # Seconds without news before a silent run counts as interrupted.


@dataclass
class WorkflowData:
    runs: list[WorkflowRun] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    checked: int = 0
    not_read: int = 0  # Recent runs above the limit for one directory.
    not_own: int = 0  # Logs of other users, which are never read.


def running_engines(uid: int, processes: Path = Path("/proc")) -> dict[str, set[str]]:
    """Directories of the user's own Snakemake and Nextflow processes, here."""
    found: dict[str, set[str]] = {snakemake.ENGINE: set(), nextflow.ENGINE: set()}
    try:
        entries = [entry for entry in processes.iterdir() if entry.name.isdigit()]
    except OSError:
        return found
    for entry in entries:
        try:
            if entry.stat().st_uid != uid:
                continue
            words = (entry / "cmdline").read_bytes().split(b"\0")[:40]
            directory = os.readlink(entry / "cwd")
        except OSError:
            continue  # It has ended, or it is protected.
        names = {word.rpartition(b"/")[2] for word in words}
        if names & {b"snakemake"} or b"snakemake/__main__.py" in b"\0".join(words):
            found[snakemake.ENGINE].add(directory)
        if b"nextflow" in names or b"nextflow.cli.Launcher" in names:
            found[nextflow.ENGINE].add(directory)
    return found


def _with_parents(directory: str) -> Iterable[Path]:
    path = Path(directory)
    home = Path.home()
    for number, candidate in enumerate((path, *path.parents)):
        if number > MAX_PARENTS or candidate == Path("/"):
            return
        yield candidate
        if candidate == home:
            return


class Workflows:
    """Read runs again only if their logs have changed."""

    def __init__(self, uid: int, days: int, most: int) -> None:
        self.uid, self.days, self.most = uid, days, most
        self._cache: dict[Path, tuple[tuple[int, int], WorkflowRun | None]] = {}

    def collect(self, directories: Iterable[Path], jobs: list[Job]) -> WorkflowData:
        data = WorkflowData()
        engines = running_engines(self.uid)
        places: dict[Path, None] = {}
        for directory in directories:
            places[directory] = None
        active = [name for names in engines.values() for name in names]
        jobs_first = sorted(jobs, key=lambda job: job.submitted or 0, reverse=True)
        for name in [*active, *dict.fromkeys(job.work_dir for job in jobs_first)]:
            if name:
                places.update(dict.fromkeys(_with_parents(name)))
        if len(places) > MAX_DIRECTORIES:
            data.warnings.append(
                f"Workflows: only {MAX_DIRECTORIES:,} of {len(places):,} directories "
                "were checked. Name the others with --workflows"
            )
        since = int(time.time()) - self.days * 86400
        real: set[Path] = set()
        for place in list(places)[:MAX_DIRECTORIES]:
            data.checked += 1
            try:
                if (place / snakemake.LOGS).is_dir():
                    directory = place.resolve()
                    if directory not in real:
                        real.add(directory)
                        self._snakemake(directory, since, data)
                if (place / nextflow.HISTORY).is_file():
                    directory = place.resolve()
                    if directory / "nextflow" not in real:
                        real.add(directory / "nextflow")
                        self._nextflow(directory, since, data)
            except OSError as error:
                data.warnings.append(f"Workflows: {place}: {error.strerror}")
        for run in data.runs:
            _settle(run, jobs, engines[run.engine])
        data.runs.sort(key=lambda run: run.started or 0, reverse=True)
        return data

    def _snakemake(self, directory: Path, since: int, data: WorkflowData) -> None:
        logs = sorted((directory / snakemake.LOGS).glob("*.snakemake.log"))
        for path in reversed(logs[: -self.most]):
            if path.stat().st_mtime < since:
                break
            data.not_read += 1
        for path in reversed(logs[-self.most :]):
            info = path.stat()
            if info.st_mtime < since:
                break
            signature = (info.st_size, info.st_mtime_ns)
            known = self._cache.get(path)
            if known is None or known[0] != signature:
                try:
                    run = snakemake.read_log(path, directory, self.uid)
                except NotOwn:
                    data.not_own += 1
                    continue
                except NotReadable as error:
                    data.warnings.append(f"Workflows: {path}: {error}")
                    continue
                known = signature, run
                self._cache[path] = known
            if known[1] is not None:
                run = _copy(known[1])
                if run.status == "unknown" and info.st_mtime > time.time() - _RECENT:
                    run.status, run.evidence = "running", "its log is recent"
                data.runs.append(run)

    def _nextflow(self, directory: Path, since: int, data: WorkflowData) -> None:
        try:
            runs, problems = nextflow.read_runs(
                directory, self.uid, since=since, most=self.most
            )
        except NotOwn:
            data.not_own += 1
            return
        except NotReadable as error:
            data.warnings.append(f"Workflows: {directory}: {error}")
            return
        data.runs += runs
        data.warnings += [f"Workflows: {directory}: {text}" for text in problems]


def _copy(run: WorkflowRun) -> WorkflowRun:
    """The cached run must not change when Slurm adds information."""
    return deepcopy(run)


def _settle(run: WorkflowRun, jobs: list[Job], directories: set[str]) -> None:
    """Link tasks and jobs, and decide the status of a run without an ending."""
    known = {job.raw_id: job for job in jobs}
    known.update({job.id: job for job in jobs})
    active = 0
    for task in run.tasks:
        for number in task.earlier_ids:
            earlier = known.get(number)
            if earlier is not None and not _other_job(task, earlier):
                earlier.workflow, earlier.stage = run.id, task.stage
        job = known.get(task.slurm_id) if task.slurm_id else None
        if job is None or _other_job(task, job):
            continue
        job.workflow, job.stage = run.id, task.stage
        active += not job.finished
        if task.state == "running" and job.group == "pending":
            task.state = "pending"
        if job.elapsed is not None and job.finished:
            task.seconds = job.elapsed  # Without the time in the queue.
        if job.max_rss:
            task.max_rss = job.max_rss
        if task.state == "failed":
            task.logs = list(dict.fromkeys([*task.logs, *job.logs]))
            job.logs = task.logs  # The rule's own log says more than Slurm's.
            task.exit_code = task.exit_code or job.exit_code
    if run.status not in ("unknown", "running"):
        return
    if run.directory in directories:
        run.status, run.evidence = "running", "its process is running on this computer"
    elif active:
        run.status = "running"
        run.evidence = f"{active} of its Slurm jobs are in the queue"
    elif run.status == "unknown":
        run.evidence += ", and nothing shows that it is still running"
        for task in run.tasks:
            if task.state in ("running", "pending"):
                task.state = "unknown"


def _other_job(task: Task, job: Job) -> bool:
    """Slurm can use a number again after a long time."""
    if task.submitted is None or job.submitted is None:
        return False
    return abs(task.submitted - job.submitted) > 86400
