"""Collect the current user's jobs with Slurm's own commands.

`squeue` knows the queue, and `sacct` the history and the measured usage. Clusters
differ in what they offer, so everything except `squeue` or `sacct` is optional.
"""

import re
import time
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field, fields
from pathlib import Path
from typing import TypeVar

from mbitools_monitor.commands import CommandError, run
from mbitools_monitor.model import Capability, Job, Partition
from mbitools_monitor.units import (
    count_gpus,
    count_tasks,
    is_nothing,
    parse_duration,
    parse_int,
    parse_limit,
    parse_resources,
    parse_size,
    parse_time,
)

T = TypeVar("T")

SEPARATOR = "\x1f"  # Names can contain any printable character.
_QUEUE = {
    "id": "%i",
    "raw": "%A",
    "user": "%u",
    "account": "%a",
    "partition": "%P",
    "state": "%T",
    "reason": "%r",
    "submit": "%V",
    "start": "%S",
    "used": "%M",
    "limit": "%l",
    "cpus": "%C",
    "nodes": "%D",
    "node_list": "%N",
    "dependency": "%E",
    "tasks": "%K",
    "work_dir": "%Z",
    "name": "%j",
}
_QUEUE_DETAILS = ("JobID", "UserName", "tres-alloc", "StdOut", "StdErr")
_REQUIRED = ("JobID", "JobIDRaw", "User", "State", "Submit")
_OPTIONAL = (
    "Account Partition ExitCode Start End ElapsedRaw TimelimitRaw ReqCPUS AllocCPUS "
    "ReqMem ReqTRES AllocTRES NNodes NTasks TotalCPU MaxRSS TRESUsageInAve NodeList "
    "Reason WorkDir StdOut StdErr SubmitLine JobName"
).split()
_LOG_CHECKS = 1000  # Each one asks the filesystem, which can be slow.


CONFIGURATION = "Slurm configuration"


@dataclass
class SlurmData:
    jobs: list[Job] = field(default_factory=list)
    partitions: list[Partition] = field(default_factory=list)
    capabilities: list[Capability] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    cluster: str = ""
    usage_note: str = ""
    queue_read: bool = False


def split_rows(text: str, width: int) -> tuple[list[list[str]], int]:
    """Split output in rows of ``width`` fields. Also count the unusable rows.

    A field can contain line breaks, so a short row continues on the next line.
    """
    rows: list[list[str]] = []
    bad, pending = 0, ""
    for line in text.split("\n"):
        joined = f"{pending}\n{line}" if pending else line
        count = joined.count(SEPARATOR) + 1
        if count == width:
            rows.append(joined.split(SEPARATOR))
            pending = ""
        elif count < width:
            pending = joined
        else:  # The previous line was cut: start again from this one.
            bad += 1
            fits = line.count(SEPARATOR) + 1 == width
            if fits:
                rows.append(line.split(SEPARATOR))
            pending = ""
    if pending.strip():
        bad += 1
    return rows, bad


def _text(value: str) -> str:
    return "" if is_nothing(value) else value.strip()


def _state(value: str) -> str:
    return (value.split() or ["UNKNOWN"])[0].rstrip("+").upper()


def read_queue(text: str, user: str) -> tuple[list[Job], int]:
    """Read the output of `squeue`. Other users' jobs are dropped, if any."""
    rows, bad = split_rows(text, len(_QUEUE))
    jobs = []
    for values in rows:
        row = dict(zip(_QUEUE, values, strict=True))
        if row["user"] != user or not row["raw"].strip().isdigit():
            continue
        state = _state(row["state"])
        waiting = state == "PENDING"
        cpus = parse_int(row["cpus"])
        start = parse_time(row["start"])
        used = parse_duration(row["used"])
        jobs.append(
            Job(
                id=row["id"].strip(),
                raw_id=row["raw"].strip(),
                name=row["name"],
                account=_text(row["account"]),
                partition=_text(row["partition"]),
                state=state,
                reason=_text(row["reason"]),
                submitted=parse_time(row["submit"]),
                started=None if waiting else start,
                expected_start=start if waiting else None,
                elapsed=None if waiting or used is None else int(used),
                time_limit=parse_limit(row["limit"]),
                nodes=parse_int(row["nodes"]),
                node_list=_text(row["node_list"]),
                requested_cpus=cpus if waiting else None,
                allocated_cpus=None if waiting else cpus,
                dependency=_text(row["dependency"]),
                work_dir=_text(row["work_dir"]),
                waiting_tasks=count_tasks(row["tasks"]) if "[" in row["id"] else None,
                in_queue=True,
            )
        )
        if jobs[-1].finished:  # Slurm lists finished jobs for a few minutes.
            jobs[-1].in_queue = False
    return jobs, bad


def add_queue_details(jobs: list[Job], text: str, user: str) -> None:
    """Add log paths and resources, which need a second format of `squeue`."""
    known = {job.raw_id: job for job in jobs}
    for number, name, tres, output, errors in split_rows(text, 5)[0]:
        job = known.get(number.strip())
        if job is None or name.strip() != user:
            continue
        _set_resources(job, parse_resources(tres), requested=job.group == "pending")
        paths = [_expand(p, job, user) for p in (output, errors) if _text(p)]
        job.logs = [path for path in dict.fromkeys(paths) if path]
        job.stage = _snakemake_rule(output)


def _set_resources(job: Job, resources: dict[str, str], *, requested: bool) -> None:
    if not resources:
        return
    memory = parse_size(resources.get("mem", ""))
    cpus = parse_int(resources.get("cpu", ""))
    if requested:
        job.requested_memory = memory or job.requested_memory
        job.requested_cpus = cpus or job.requested_cpus
        job.requested_gpus = count_gpus(resources)
    else:
        job.allocated_memory = memory or job.allocated_memory
        job.allocated_cpus = cpus or job.allocated_cpus
        job.allocated_gpus = count_gpus(resources)


def accounting_fields(help_text: str) -> list[str]:
    """The wanted fields that this version of `sacct` offers."""
    offered = {name.lower() for name in help_text.split()}
    missing = [name for name in _REQUIRED if name.lower() not in offered]
    if missing:
        raise CommandError("failed", f"sacct has no field {missing[0]}")
    return [*_REQUIRED, *(name for name in _OPTIONAL if name.lower() in offered)]


def read_accounting(text: str, names: list[str], user: str) -> tuple[list[Job], int]:
    """Read the output of `sacct`, with one row for each job and each step."""
    rows, bad = split_rows(text, len(names))
    jobs: dict[str, Job] = {}
    uses: dict[str, str] = {}
    for values in rows:
        row = {name: "" for name in _OPTIONAL} | dict(zip(names, values, strict=True))
        number, _, step = row["JobIDRaw"].strip().partition(".")
        if step:
            if number in jobs:
                _add_step(jobs[number], row)
            continue
        if row["User"].strip() != user or not number.isdigit():
            continue
        jobs[number] = _accounting_job(row, number)
        uses[number] = row["SubmitLine"]
    for number, job in jobs.items():
        job.stage = _snakemake_rule(uses[number])
        if job.logs:  # Newer versions give them, but with placeholders.
            expanded = [_expand(path, job, user) for path in job.logs]
            job.logs = [path for path in expanded if path]
        else:
            # The line itself can contain secrets, so it is not kept.
            job.logs = _logs_from_command(uses[number], job, user)
    return list(jobs.values()), bad


def _accounting_job(row: dict[str, str], number: str) -> Job:
    state = _state(row["State"])
    job = Job(
        id=row["JobID"].strip(),
        raw_id=number,
        name=row["JobName"],
        account=_text(row["Account"]),
        partition=_text(row["Partition"]),
        state=state,
        reason=_text(row["Reason"]),
        submitted=parse_time(row["Submit"]),
        started=parse_time(row["Start"]),
        ended=parse_time(row["End"]),
        elapsed=parse_int(row["ElapsedRaw"]),
        nodes=parse_int(row["NNodes"]),
        node_list="" if row["NodeList"] == "None assigned" else _text(row["NodeList"]),
        requested_cpus=parse_int(row["ReqCPUS"]) or None,
        allocated_cpus=parse_int(row["AllocCPUS"]) or None,
        work_dir=_text(row["WorkDir"]),
        logs=[p for p in dict.fromkeys((row["StdOut"], row["StdErr"])) if _text(p)],
        out_of_memory=state == "OUT_OF_MEMORY",
        from_accounting=True,
    )
    if job.group == "pending":
        job.elapsed = None
    minutes = parse_int(row["TimelimitRaw"])
    if minutes is not None and minutes < 365 * 1440:
        job.time_limit = minutes * 60
    if "[" in job.id:
        job.waiting_tasks = count_tasks(job.id.partition("[")[2].rstrip("]"))
    _set_resources(job, parse_resources(row["ReqTRES"]), requested=True)
    _set_resources(job, parse_resources(row["AllocTRES"]), requested=False)
    if job.requested_memory is None:
        job.requested_memory = _requested_memory(row["ReqMem"], job)
    code, _, signal = row["ExitCode"].partition(":")
    if job.finished:
        job.exit_code, job.signal = parse_int(code), parse_int(signal)
        if job.signal and job.signal > 64:  # Slurm marks lack of memory with 125.
            job.signal = None
        job.cpu_seconds = parse_duration(row["TotalCPU"])
    if match := re.search(r"CANCELLED by (\d+)", row["State"]):
        job.cancelled_by = match[1]
    return job


def _requested_memory(text: str, job: Job) -> int | None:
    """Versions before 21.08 give memory for each node (4Gn) or each CPU (4Gc)."""
    text = text.strip()
    if text.endswith(("n", "c")):
        size = parse_size(text[:-1])
        factor = job.nodes if text.endswith("n") else job.requested_cpus
        return size * factor if size and factor else None
    return parse_size(text) or None


def _add_step(job: Job, row: dict[str, str]) -> None:
    job.out_of_memory |= _state(row["State"]) == "OUT_OF_MEMORY"
    if not job.finished:
        return  # Slurm records usage when a step ends.
    # A maximum of zero means that the step ended before it was measured.
    size = parse_size(row["MaxRSS"]) or 0
    if size > (job.max_rss or 0):
        job.max_rss, job.max_rss_tasks = size, parse_int(row["NTasks"])
    used = parse_resources(row["TRESUsageInAve"])
    percent = parse_int(used.get("gres/gpuutil", ""))
    if percent is not None:
        job.gpu_utilization = max(percent, job.gpu_utilization or 0)


def _expand(path: str, job: Job, user: str) -> str:
    """Fill in the placeholders of a log path. An unknown one gives nothing."""
    parent, _, index = job.id.partition("_")
    values = {
        "%": "%",
        "j": job.raw_id,
        "A": parent if index else job.raw_id,
        "a": index,
        "x": job.name,
        "u": user,
    }

    def value(match: re.Match[str]) -> str:
        found = values.get(match[2])
        if found is None or not found:
            raise KeyError(match[2])
        return found.zfill(min(int(match[1] or 0), 10)) if found.isdigit() else found

    try:
        filled = re.sub(r"%(\d*)(.)", value, path.strip())
    except KeyError:
        return ""
    return str(Path(job.work_dir, filled)) if job.work_dir or filled[:1] == "/" else ""


def _snakemake_rule(text: str) -> str:
    """The rule of a job that Snakemake 8 or later submitted.

    It is part of the log path. Such jobs have an unreadable name, and the log of
    their workflow can be gone, or be too old to be read.
    """
    match = re.search(r"/\.snakemake/slurm_logs/(?:rule|group)_([^/\s]+)/", text)
    return match[1] if match else ""


# The value can be in quotes. `sacct` shows double quotes as backticks.
_LOG_OPTION = re.compile(
    r"\s(?:--(?:output|error)(?:=|\s+)|-[oe]\s*)(?:([\"'`])(.*?)\1|(\S+))", re.DOTALL
)


def _logs_from_command(command: str, job: Job, user: str) -> list[str]:
    """Find the log paths in the command that submitted a job.

    Workflow engines write very long lines, so the line is searched and not split in
    words, which took most of the time of a collection.
    """
    found = []
    for match in _LOG_OPTION.finditer(re.split(r"\s--wrap\b", command, maxsplit=1)[0]):
        path = match[2] or match[3] or ""
        # The option may belong to the script. A job number shows that it does not.
        if re.search(r"%\d*[jA]", path):
            found.append(_expand(path, job, user))
    return [path for path in dict.fromkeys(found) if path]


def find_logs(jobs: list[Job]) -> None:
    """Keep the logs that exist, or else look for the default name."""
    checks = 0
    wanted = [job for job in jobs if job.group in ("failed", "running", "unknown")]
    for job in sorted(wanted, key=lambda job: job.ended or 0, reverse=True):
        default = f"slurm-{job.id if '_' in job.id else job.raw_id}.out"
        paths = [*job.logs]
        if job.work_dir:
            paths.append(str(Path(job.work_dir, default)))
        checks += len(paths)
        if checks > _LOG_CHECKS:
            job.logs = []
            continue
        job.logs = [path for path in dict.fromkeys(paths) if _exists(path)]
    for job in jobs:
        if job.group in ("pending", "completed", "cancelled"):
            job.logs = []  # They are not shown, so they are not checked.


def _exists(path: str) -> bool:
    try:
        return path != "/dev/null" and Path(path).is_file()
    except (OSError, ValueError):
        return False


_MISSING: tuple[object, ...] = (None, "", [], False)


def merge(queue: list[Job], history: list[Job], *, asked: int) -> list[Job]:
    """Combine both sources. ``asked`` is when the queue was read, before `sacct`."""
    merged = {job.raw_id: job for job in history}
    queued = {job.raw_id for job in queue}
    for job in history:
        # Accounting can miss the end of a job, for example after a crash.
        recent = max(job.submitted or 0, job.started or 0) >= asked - 60
        if job.raw_id not in queued and not job.finished:
            if job.group == "pending" and not recent:
                merged.pop(job.raw_id)
            elif not recent:
                job.state = "UNKNOWN"
    for live in queue:
        old = merged.get(live.raw_id)
        if old is None:
            merged[live.raw_id] = live
            continue
        ended_since = old.finished and not live.finished
        # For array tasks, one of the two sources can give a wrong path.
        logs = list(dict.fromkeys([*live.logs, *old.logs]))
        for item in fields(Job):
            value = getattr(live, item.name)
            if ended_since and getattr(old, item.name) not in _MISSING:
                continue
            if value not in _MISSING and not (ended_since and item.name == "in_queue"):
                setattr(old, item.name, value)
        old.logs = logs
    return list(merged.values())


def read_partitions(text: str) -> list[Partition]:
    """Read the output of `sinfo`, with one row for each kind of node."""
    partitions: dict[str, Partition] = {}
    for name, available, limit, count, state in split_rows(text, 5)[0]:
        found = partitions.setdefault(
            name, Partition(name, available == "up", parse_limit(limit))
        )
        state = state.rstrip("*~#!%$@^-+").lower()
        found.node_states[state] = found.node_states.get(state, 0) + (
            parse_int(count) or 0
        )
    return list(partitions.values())


def read_config(text: str) -> dict[str, str]:
    pairs = (line.partition("=") for line in text.splitlines() if "=" in line)
    return {name.strip(): value.strip() for name, _, value in pairs}


class Slurm:
    """Ask Slurm for the jobs of one user, as gently as possible."""

    def __init__(self, user: str, uid: int, days: int, timeout: float) -> None:
        self.user, self.uid = user, uid
        self.days, self.timeout = days, timeout
        self._config: dict[str, str] | None = None
        self._fields: list[str] | None = None
        self._silent = False  # The controller gave no answer this time.

    def collect(self) -> SlurmData:
        data = SlurmData()
        self._silent = False
        config = self._attempt(data, CONFIGURATION, self._read_config) or {}
        data.cluster = config.get("ClusterName", "")
        asked = int(time.time())
        queue = self._attempt(data, "Queue (squeue)", self._read_queue)
        data.queue_read = queue is not None
        accounting = config.get("AccountingStorageType", "")
        if accounting.endswith("/none"):
            history = None
            detail = "this cluster keeps no job history"
            data.capabilities.append(Capability("History (sacct)", False, detail))
        else:
            history = self._attempt(data, "History (sacct)", self._read_history)
        if queue is None:
            data.jobs = history or []
        else:
            data.jobs = merge(queue, history or [], asked=asked)
        partitions = self._attempt(data, "Partitions (sinfo)", self._read_partitions)
        data.partitions = partitions or []
        data.usage_note = self._usage_note(config, history is not None)
        name = "Usage (CPU and memory)"
        note = data.usage_note or "recorded when a job ends"
        data.capabilities.append(Capability(name, not data.usage_note, note))
        for job in data.jobs:
            if job.cancelled_by.isdigit():
                own = int(job.cancelled_by) == self.uid
                job.cancelled_by = "you" if own else "another user or an administrator"
        find_logs(data.jobs)
        return data

    def _attempt(
        self, data: SlurmData, name: str, read: Callable[[], tuple[T, int]]
    ) -> T | None:
        """Read one source. A failure is recorded, and the others are still used."""
        try:
            result, bad = read()
        except CommandError as error:
            data.capabilities.append(Capability(name, False, str(error)))
            if error.kind != "missing":
                data.warnings.append(f"{name}: {error}")
            return None
        data.capabilities.append(Capability(name, True, "available"))
        if bad:
            data.warnings.append(f"{name}: {bad:,} unreadable rows were left out")
        return result

    def _ask(self, command: list[str]) -> str:
        """Ask the controller. If it is silent, do not wait for it or load it again."""
        if self._silent:
            raise CommandError("timeout", "not asked, because Slurm did not answer")
        try:
            return run(command, self.timeout)
        except CommandError as error:
            self._silent = error.kind == "timeout"
            raise

    def _read_config(self) -> tuple[dict[str, str], int]:
        if self._config is None:
            text = self._ask(["scontrol", "show", "config"])
            self._config = read_config(text)
        return self._config, 0

    def _read_queue(self) -> tuple[list[Job], int]:
        command = ["squeue", "--noheader", "--states=all", f"--user={self.user}"]
        text = self._ask([*command, "-o", SEPARATOR.join(_QUEUE.values())])
        jobs, bad = read_queue(text, self.user)
        if jobs:
            wanted = ",".join(f"{name}:{SEPARATOR}" for name in _QUEUE_DETAILS)
            # Older versions do not know this format, and nothing depends on it.
            for text in self._optional([*command, "-O", wanted]):
                lines = (line.removesuffix(SEPARATOR) for line in text.splitlines())
                add_queue_details(jobs, "\n".join(lines), self.user)
        return jobs, bad

    def _optional(self, command: list[str]) -> Iterator[str]:
        try:
            yield self._ask(command)
        except CommandError:
            return

    def _read_history(self) -> tuple[list[Job], int]:
        if self._fields is None:
            text = run(["sacct", "--helpformat"], self.timeout)
            self._fields = accounting_fields(text)
        command = ["sacct", "--noheader", "--parsable2", f"--delimiter={SEPARATOR}"]
        command += [f"--user={self.user}", f"--starttime=now-{self.days}days"]
        command += [f"--format={','.join(self._fields)}"]
        return read_accounting(run(command, self.timeout), self._fields, self.user)

    def _read_partitions(self) -> tuple[list[Partition], int]:
        layout = SEPARATOR.join(("%R", "%a", "%l", "%D", "%T"))
        text = self._ask(["sinfo", "--noheader", "-o", layout])
        return read_partitions(text), 0

    def _usage_note(self, config: dict[str, str], history: bool) -> str:
        if not history:
            return "not available, because the job history cannot be read"
        if config.get("JobAcctGatherType", "").endswith("/none"):
            return "not available: this cluster does not measure jobs"
        return ""
