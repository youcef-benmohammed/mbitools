"""Read workflow runs from .nextflow/history and the .nextflow.log files.

Nextflow must run in the usual way, with its log in the launch directory. Command
lines can contain passwords, so only the name of the pipeline is kept.
"""

import re
import shlex
from datetime import datetime
from pathlib import Path

from mbitools_monitor.files import NotReadable, own_lines
from mbitools_monitor.model import Task, WorkflowRun
from mbitools_monitor.units import is_nothing, parse_duration

ENGINE = "Nextflow"
HISTORY = Path(".nextflow/history")

_STATUS = {"OK": "completed", "ERR": "failed"}
_LINE_TIME = re.compile(r"(\w{3})-(\d\d) (\d\d:\d\d:\d\d)\.\d+ ")
_LAUNCH = re.compile(r"Launching `.*` \[([\w-]+)\]")
_VERSION = re.compile(r"N E X T F L O W  ~  version (\S+)")
_SUBMITTED = re.compile(r"\] [Ss]ubmitted process (.+) > jobId: (\S+?);")
_LOCAL = re.compile(r"\[(\w\w/\w{6})\] (Submitted|Cached|Re-submitted) process > (.+)")
_DONE = re.compile(
    r"Task completed > TaskHandler\[(?:jobId: (\S+); )?id: (\d+); name: (.+?); "
    r"status: (\w+); exit: (\S+); error: (.*?); workDir: (\S+)"
    r"(?: started: (\d+))?(?:; exited: ([^;\s]+))?"
)
_LOGS = 30


def stage_of(name: str) -> tuple[str, str]:
    """Split a task name such as ALIGN (sample 1)."""
    stage, bracket, tag = name.partition(" (")
    return stage, tag.removesuffix(")") if bracket else ""


def _timestamp(text: str) -> int | None:
    try:
        # Nextflow writes more decimals than Python 3.11 accepts.
        text = re.sub(r"(\.\d{6})\d+", r"\1", text.strip())
        return int(datetime.fromisoformat(text).timestamp())
    except (ValueError, OverflowError):
        return None


def _pipeline(command: str) -> str:
    """Take the pipeline's name from a command, and nothing else."""
    try:
        words = shlex.split(command)
    except ValueError:
        words = command.split()
    if "run" not in words:
        return "pipeline"
    following = words[words.index("run") + 1 :]
    # Options can come first. Only a known kind of name is safe to show.
    for word in following:
        if re.fullmatch(r"[\w./:-]+\.nf|[\w.-]+/[\w.-]+|https?://[\w./-]+", word):
            return Path(word).name
    return "pipeline"


def read_history(path: Path, directory: Path, uid: int) -> list[WorkflowRun]:
    """Read the list of runs. Raises NotReadable."""
    runs = []
    for line in own_lines(path, uid):
        parts = line.split("\t")
        if len(parts) != 7:
            continue
        start, duration, name, status, _, _, command = parts
        started = _timestamp(start)
        seconds = None if is_nothing(duration) else parse_duration(duration)
        run = WorkflowRun(
            id=f"nextflow:{directory}:{name}",
            engine=ENGINE,
            name=f"{_pipeline(command)} [{name}]",
            directory=str(directory),
            status=_STATUS.get(status, "unknown"),
            started=started,
        )
        if run.status == "unknown":
            run.evidence = "the history has no ending"
        else:
            run.evidence = f"the history says {status}"
            if started is not None and seconds is not None:
                run.ended = started + int(seconds)
        runs.append(run)
    return runs


def read_log(path: Path, uid: int, year: int) -> tuple[str, str, list[Task]]:
    """Read one log: the name of the run, the version and its tasks."""
    name = version = ""
    tasks: dict[str, Task] = {}
    slurm: dict[str, str] = {}

    def when(line: str) -> int | None:
        match = _LINE_TIME.match(line)
        if not match:
            return None
        try:
            text = f"{year} {match[1]} {match[2]} {match[3]}"
            return int(datetime.strptime(text, "%Y %b %d %H:%M:%S").timestamp())
        except (ValueError, OverflowError):
            return None

    for line in own_lines(path, uid):
        if match := _SUBMITTED.search(line):
            slurm[match[1]] = match[2]
        elif match := _LOCAL.search(line):
            stage, tag = stage_of(match[3])
            cached = match[2] == "Cached"
            known = tasks.get(match[3])
            tasks[match[3]] = Task(
                id=match[1],
                stage=stage,
                state="completed" if cached else "running",
                label=tag,
                slurm_id=slurm.get(match[3], ""),
                submitted=when(line),
                attempts=known.attempts + 1 if known else 1,
                cached=cached,
            )
        elif match := _DONE.search(line):
            _finish(tasks, match, when(line))
        elif not name and (match := _LAUNCH.search(line)):
            name = match[1]
        elif not version and (match := _VERSION.search(line)):
            version = match[1]
    return name, version, list(tasks.values())


def _finish(tasks: dict[str, Task], match: re.Match[str], logged: int | None) -> None:
    number, _, name, _, code, error, work_dir, started, exited = match.groups()
    stage, tag = stage_of(name)
    task = tasks.setdefault(name, Task(id=name, stage=stage, label=tag))
    task.slurm_id = number or task.slurm_id
    # The status is COMPLETED even if the exit code shows a failure.
    task.exit_code = int(code) if code.isdigit() else None
    good = task.exit_code == 0 and error in ("-", "")
    task.state = "completed" if good else "failed"
    task.ended = _timestamp(exited or "") or logged
    if started and task.ended is not None:
        task.seconds = max(task.ended - int(started) // 1000, 0)
    elif not task.slurm_id and task.submitted is not None and task.ended is not None:
        task.seconds = max(task.ended - task.submitted, 0)  # It ran at once.
    if not good:
        task.message = "" if error == "-" else error[:500]
        task.logs = [f"{work_dir}/{name}" for name in (".command.log", ".command.err")]


def read_runs(
    directory: Path, uid: int, *, since: int, most: int
) -> tuple[list[WorkflowRun], list[str]]:
    """Read the recent runs of one launch directory. Raises NotReadable."""
    runs = read_history(directory / HISTORY, directory, uid)
    runs = [run for run in runs if (run.ended or run.started or 0) >= since][-most:]
    wanted = {run.id.rpartition(":")[2]: run for run in runs}
    problems = []
    # The current log is .nextflow.log, and older ones have a number.
    for number in range(_LOGS):
        path = directory / f".nextflow.log{f'.{number}' if number else ''}"
        if not wanted or not path.is_file():
            break
        started = path.stat().st_mtime
        year = datetime.fromtimestamp(started).year
        try:
            name, version, tasks = read_log(path, uid, year)
        except NotReadable as error:
            problems.append(f"{path.name}: {error}")
            continue
        run = wanted.pop(name, None)
        if run is None:
            continue
        run.version, run.tasks, run.log = version, tasks, str(path)
        run.done = sum(task.state == "completed" for task in tasks)
        if run.status == "failed":
            for task in tasks:  # Nextflow stops them when another task fails.
                if task.state == "running":
                    task.state = "cancelled"
    for run in wanted.values():
        run.evidence += "; its log is gone, so tasks are not known"
    return runs, problems
