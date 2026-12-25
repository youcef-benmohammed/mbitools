"""Read workflow runs from the logs that Snakemake writes in .snakemake/log.

The logs of versions 7, 8 and 9 have the same structure, with small differences. They
are the only source that links a rule to its Slurm job: since version 8, all jobs of a
run have the same unreadable name.
"""

import re
from datetime import datetime
from pathlib import Path

from mbitools_monitor.files import own_lines
from mbitools_monitor.model import Task, WorkflowRun

ENGINE = "Snakemake"
LOGS = Path(".snakemake/log")

_TIME = re.compile(r"\[(\w{3} \w{3} +\d+ \d\d:\d\d:\d\d \d{4})\]")
_RULE = re.compile(r"(?:local)?(?:rule|checkpoint) ([^\s:]+):")
_ERROR = re.compile(r"Error in (?:rule|group) ([^\s,:]+)")
_FIELD = re.compile(r"    (\w[\w ]*): ?(.*)")
_FINISHED = re.compile(r"Finished job(?:id)?:? (\d+)\b")
_STEPS = re.compile(r"(\d+) of (\d+) steps \(")
_SUBMITTED = (
    # Version 7 with --cluster, then the Slurm executor of versions 8 and 9.
    re.compile(r"Submitted (?:job|group job) (\S+) with external jobid '(.*)'"),
    re.compile(
        r"Job (\d+) has been submitted with SLURM jobid (\S+?)"
        r"(?: \(log: (.*)\))?\.?$"
    ),
)
_COUNT = re.compile(r"(\S+)\s+(\d+)(?:\s+\d+\s+\d+)?\s*")
_RETRY = re.compile(r"Trying to restart job (\d+)")
_VERSION = re.compile(r"  Snakemake version: (\S+)")
_LAST_NUMBER = re.compile(r"(\d+)\D*$")
_STOPPED = ("Terminating processes on user request", "Cancelling snakemake")
_FAILED = (
    "Exiting because a job execution failed",
    "WorkflowError",
    "At least one job did not complete successfully",
)
_DRY_RUN = "This was a dry-run"


def _time(text: str) -> int | None:
    try:
        return int(datetime.strptime(text, "%a %b %d %H:%M:%S %Y").timestamp())
    except (ValueError, OverflowError):
        return None


def _started(path: Path) -> int | None:
    """Read the start from the name of the log, such as 2026-01-31T120000.123456."""
    try:
        return int(datetime.strptime(path.name[:17], "%Y-%m-%dT%H%M%S").timestamp())
    except (ValueError, OverflowError):
        return None


class _Reader:
    """Follow one log, line by line."""

    def __init__(self, run: WorkflowRun) -> None:
        self.run = run
        self.tasks: dict[str, Task] = {}
        self.now = run.started
        self.idle = False
        self.finished = self.failed = self.stopped = self.dry_run = False
        self.last_error = ""
        self._in_error = False
        self._fields: dict[str, str] | None = None
        self._stage = ""
        self._is_error = False
        self._counting = False

    def line(self, line: str) -> None:
        if self._counting and self._count(line):
            return
        if self._in_error:
            self._in_error = False
            if line.strip():
                self.last_error = line.strip()
                return
        if self._fields is not None:
            field = _FIELD.match(line)
            if field:
                self._fields[field[1]] = field[2]
                return
            if line.startswith("    "):
                return
            self._close()
        if match := _TIME.fullmatch(line.strip()):
            self.now = _time(match[1]) or self.now
        elif match := _RULE.match(line) or _ERROR.match(line):
            self._fields, self._stage = {}, match[1]
            self._is_error = line.startswith("Error")
        elif match := _FINISHED.match(line):
            self._end(match[1], "completed")
        elif match := _STEPS.match(line):
            self.run.done, self.run.total = int(match[1]), int(match[2])
            self.finished = self.run.done == self.run.total
        elif match := _RETRY.match(line):
            if task := self.tasks.get(match[1]):
                task.attempts += 1
                if task.slurm_id:
                    task.earlier_ids.append(task.slurm_id)
                task.state, task.slurm_id = "pending", ""
        elif line == "Job stats:":
            self._counting = True
            self.run.expected.clear()
        elif match := _VERSION.match(line):
            self.run.version = match[1]
        elif line.startswith("Nothing to be done"):
            self.finished = self.idle = True
            self.run.total = 0
        elif line.startswith(_STOPPED):
            self.stopped = True
        elif line.startswith(_FAILED):
            self.failed = True
            if line.startswith("WorkflowError"):
                self.last_error = line
                self._in_error = True  # Its text is on the next line.
        elif line.startswith(_DRY_RUN):
            self.dry_run = True
        else:
            self._submission(line)

    def _count(self, line: str) -> bool:
        """Read the table with the number of tasks for each rule."""
        words = line.split()
        if match := _COUNT.fullmatch(line.strip()):
            if match[1] != "total":
                self.run.expected[match[1]] = int(match[2])
                return True
        elif words[:2] == ["job", "count"] or line.startswith("---"):
            return True
        self._counting = False
        return bool(match)

    def _submission(self, line: str) -> None:
        for pattern in _SUBMITTED:
            match = pattern.match(line)
            task = self.tasks.get(match[1]) if match else None
            if not match or not task:
                continue
            number = _LAST_NUMBER.search(match[2])
            task.slurm_id = number[1] if number else ""
            task.submitted = self.now or task.submitted
            if match.lastindex == 3 and match[3]:
                task.logs = [*task.logs, match[3]]

    def _close(self) -> None:
        """Use the block that has just ended."""
        fields, self._fields = self._fields or {}, None
        number = fields.get("jobid", "")
        if not number.isdigit():
            return
        logs = [
            name.strip()
            for name in re.sub(r" \(check log.*", "", fields.get("log", "")).split(",")
            if name.strip()
        ]
        logs = [str(Path(self.run.directory, name)) for name in logs]
        if self._is_error:
            task = self.tasks.setdefault(number, Task(number, self._stage))
            task.message = fields.get("message", "")[:500]
            task.logs = list(dict.fromkeys([*task.logs, *logs]))
            external = fields.get("external_jobid") or fields.get("cluster_jobid", "")
            if found := _LAST_NUMBER.search(external):
                task.slurm_id = found[1]
            self._end(number, "failed")
            return
        previous = self.tasks.get(number)
        self.tasks[number] = Task(
            id=number,
            stage=self._stage,
            state="running",
            label=fields.get("wildcards", ""),
            submitted=self.now,
            attempts=previous.attempts if previous else 1,
            earlier_ids=previous.earlier_ids if previous else [],
            resources=", ".join(
                f"{name}: {fields[name]}"
                for name in ("threads", "resources")
                if fields.get(name)
            ),
            logs=logs,
        )

    def _end(self, number: str, state: str) -> None:
        if task := self.tasks.get(number):
            task.state, task.ended = state, self.now
            if task.submitted is not None and self.now is not None:
                # Without a Slurm job, submission is the start.
                task.seconds = self.now - task.submitted

    def result(self) -> WorkflowRun:
        if self._fields is not None:
            self._close()
        run = self.run
        run.tasks = list(self.tasks.values())
        if self.last_error:
            run.errors.append(self.last_error[:500])
        failures = sum(task.state == "failed" for task in run.tasks)
        if self.stopped:
            run.status, run.evidence = "cancelled", "the log says that it was stopped"
        elif self.failed:
            run.status, run.evidence = "failed", "the log says that a step failed"
        elif self.idle:
            run.status, run.evidence = "completed", "there was nothing to do"
        elif self.finished:
            run.status, run.evidence = "completed", "the log says that every step ended"
        else:
            run.status, run.evidence = "unknown", "the log has no ending"
            if failures:
                run.evidence += f", and {failures} steps have failed"
        if run.status != "unknown":
            run.ended = self.now
        return run


def read_log(path: Path, directory: Path, uid: int) -> WorkflowRun | None:
    """Read one run. A dry run gives None. Raises NotReadable."""
    run = WorkflowRun(
        id=f"snakemake:{path}",
        engine=ENGINE,
        name=directory.name or str(directory),
        directory=str(directory),
        started=_started(path),
        log=str(path),
    )
    reader = _Reader(run)
    for line in own_lines(path, uid):
        reader.line(line)
    return None if reader.dry_run else reader.result()
