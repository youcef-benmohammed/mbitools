"""Build the dashboard: one HTML file that needs no server and no network."""

import base64
import hashlib
import json
import time
from collections import Counter
from collections.abc import Callable
from dataclasses import asdict
from importlib.resources import files
from typing import Any

from mbitools_monitor import __version__
from mbitools_monitor.analysis import Finding, cause_of, explain_reason
from mbitools_monitor.history import PastSnapshot, Transition, job_counts, stage_times
from mbitools_monitor.metrics import (
    Metric,
    cpu_efficiency,
    memory_efficiency,
    time_used,
)
from mbitools_monitor.model import Job, Snapshot, Task, WorkflowRun

MAX_JOBS = 20_000
MAX_TASKS = 500
JOB_COLUMNS = (
    "id raw_id name stage state group cause reason partition account submitted started "
    "ended elapsed time_limit requested_cpus allocated_cpus cpu_seconds cpu "
    "requested_memory allocated_memory max_rss memory requested_gpus allocated_gpus "
    "gpu_utilization exit_code signal node_list dependency work_dir workflow logs"
).split()


def job_record(job: Job, note: str) -> dict[str, Any]:
    """One job with its derived values, for JSON, CSV and the dashboard."""
    cpu, memory = cpu_efficiency(job, note), memory_efficiency(job, note)
    used = time_used(job)
    record = asdict(job)
    for name in ("in_queue", "from_accounting", "out_of_memory"):
        del record[name]
    record |= {
        "group": job.group,
        "cause": cause_of(job),
        "cpu": _rounded(cpu.value),
        "cpu_missing": cpu.missing,
        "memory": _rounded(memory.value),
        "memory_missing": memory.missing,
        "time": _rounded(used.value),
        "time_missing": used.missing,
        "reason_text": explain_reason(job.reason) if job.group == "pending" else "",
        "live_note": job.reason if job.group == "unknown" else "",
    }
    return record


def _rounded(value: float | None) -> float | None:
    return None if value is None else round(value, 4)


def _resource_groups(jobs: list[Job], names: dict[str, str], note: str) -> list[Any]:
    """Jobs that do the same work, with the highest value of each figure."""
    groups: dict[tuple[str, str], list[Job]] = {}
    for job in jobs:
        if job.finished and job.elapsed:
            place = job.work_dir.rpartition("/")[2] if job.stage else ""
            key = (names.get(job.workflow, place), job.label)
            groups.setdefault(key, []).append(job)

    def best(
        group: list[Job], measure: Callable[[Job], Metric]
    ) -> tuple[float | None, str]:
        found = [measure(job) for job in group]
        values = [metric.value for metric in found if metric.value is not None]
        if values:
            return _rounded(max(values)), ""
        return None, Counter(metric.missing for metric in found).most_common(1)[0][0]

    def most(values: list[Any]) -> Any:
        return max((value for value in values if value is not None), default=None)

    result = []
    for (workflow, name), group in groups.items():
        cpu, cpu_missing = best(group, lambda job: cpu_efficiency(job, note))
        memory, memory_missing = best(group, lambda job: memory_efficiency(job, note))
        used, time_missing = best(group, time_used)
        result.append(
            {
                "name": name,
                "workflow": workflow,
                "jobs": len(group),
                "cpus": most([job.allocated_cpus for job in group]),
                "cpu": cpu,
                "cpu_missing": cpu_missing,
                "memory_allocated": most([job.allocated_memory for job in group]),
                "memory_peak": most([job.max_rss for job in group]),
                "memory": memory,
                "memory_missing": memory_missing,
                "longest": most([job.elapsed for job in group]),
                "time": used,
                "time_missing": time_missing,
                "gpus": most([job.allocated_gpus for job in group]),
                "gpu": most([job.gpu_utilization for job in group]),
            }
        )
    result.sort(key=lambda item: item["longest"] * item["jobs"], reverse=True)
    return result


def _usage(jobs: list[Job], note: str) -> dict[str, Any]:
    ended = [job for job in jobs if job.finished and job.elapsed]
    measured = [job for job in ended if cpu_efficiency(job, note).value is not None]
    used = sum(job.cpu_seconds or 0 for job in measured)
    reserved = sum((job.elapsed or 0) * (job.allocated_cpus or 0) for job in measured)
    running = [job for job in jobs if job.group == "running"]
    return {
        "jobs": len(ended),
        "measured": len(measured),
        "cpu": _rounded(used / reserved) if reserved else None,
        "cpu_used": used,
        "cpu_reserved": reserved,
        "cpus_now": sum(job.allocated_cpus or 0 for job in running),
        "memory_now": sum(job.allocated_memory or 0 for job in running),
        "gpus_now": sum(job.allocated_gpus or 0 for job in running),
    }


_ORDER = {"failed": 0, "running": 1, "pending": 2, "unknown": 3}


def workflow_record(run: WorkflowRun, *, most: int = MAX_TASKS) -> dict[str, Any]:
    """One run with its stages, for JSON and the dashboard."""
    times = stage_times(run)
    by_stage: dict[str, Counter[str]] = {}
    for task in run.tasks:
        by_stage.setdefault(task.stage, Counter())[task.state] += 1
    stages = []
    for name in dict.fromkeys([*run.expected, *by_stage]):
        states = by_stage.get(name, Counter())
        expected = run.expected.get(name)
        waiting: int | None = states["pending"]
        if expected is not None:
            waiting = max(expected - sum(states.values()), 0) + states["pending"]
        stages.append(
            {
                "name": name,
                "expected": expected,
                "running": states["running"],
                "pending": waiting,
                **times.get(
                    name,
                    {"done": 0, "failed": 0, "timed": 0, "seconds": 0, "longest": 0},
                ),
            }
        )

    def relevance(task: Task) -> tuple[int, int]:
        return _ORDER.get(task.state, 4), -(task.submitted or 0)

    record = asdict(run)
    states = Counter(task.state for task in run.tasks)
    record |= {
        "tasks": [asdict(task) for task in sorted(run.tasks, key=relevance)[:most]],
        "tasks_total": len(run.tasks),
        "states": {name: states[name] for name in ("running", "pending", "failed")},
        "stages": stages,
        "time_note": "Times come from Slurm where the job is known. Otherwise they "
        "include the time in the queue."
        if run.engine == "Snakemake"
        else "Times do not include the time in the queue.",
    }
    return record


def document(
    snapshot: Snapshot,
    findings: list[Finding],
    *,
    snapshots: list[PastSnapshot] | None = None,
    transitions: list[Transition] | None = None,
    runs: list[dict[str, Any]] | None = None,
    most: int | None = None,
) -> dict[str, Any]:
    """Everything that Monitor knows, ready for JSON."""
    names = {run.id: run.name for run in snapshot.workflows}
    jobs = snapshot.jobs[:most] if most else snapshot.jobs
    return {
        "format": "mbitools-monitor",
        "format_version": 1,
        "version": __version__,
        "collected": snapshot.collected_at,
        "generated": int(time.time()),
        "user": snapshot.user,
        "cluster": snapshot.cluster,
        "days": snapshot.days,
        "complete": snapshot.complete,
        "warnings": snapshot.warnings,
        "usage_note": snapshot.usage_note,
        "capabilities": [asdict(item) for item in snapshot.capabilities],
        "partitions": [asdict(item) for item in snapshot.partitions],
        "counts": job_counts(snapshot.jobs),
        "usage": _usage(snapshot.jobs, snapshot.usage_note),
        "jobs": [job_record(job, snapshot.usage_note) for job in jobs],
        "jobs_left_out": len(snapshot.jobs) - len(jobs),
        "job_columns": JOB_COLUMNS,
        "groups": _resource_groups(snapshot.jobs, names, snapshot.usage_note),
        "workflows": [workflow_record(run) for run in snapshot.workflows],
        "findings": [asdict(finding) for finding in findings],
        "snapshots": [asdict(item) for item in snapshots or []],
        "transitions": [
            {**asdict(item), "group": Job("", "", state=item.state).group}
            for item in transitions or []
        ],
        "runs": runs or [],
    }


def to_html(content: dict[str, Any], *, refresh: int | None = None) -> str:
    """Put the data and the program of the dashboard in one page."""
    package = files("mbitools_monitor")

    def read(name: str) -> str:
        return package.joinpath(name).read_text(encoding="utf-8")

    script = read("dashboard.js")
    digest = base64.b64encode(hashlib.sha256(script.encode()).digest()).decode()
    data = json.dumps(content, ensure_ascii=False, separators=(",", ":"))
    # Inside a script element, only these characters could end the data early.
    data = data.replace("&", "\\u0026").replace("<", "\\u003c").replace(">", "\\u003e")
    # Names that are not valid UTF-8 were already replaced when they were read.
    data = data.encode("utf-8", "replace").decode()
    parts = {
        "HASH": f"sha256-{digest}",
        "REFRESH": f'<meta http-equiv="refresh" content="{refresh}">'
        if refresh
        else "",
        "CSS": read("dashboard.css"),
        "DATA": data,
        "JS": script,
    }
    # Split first, so that a name such as @@JS@@ in the data is never replaced.
    pieces = read("dashboard.html").split("@@")
    return "".join(
        parts[piece] if number % 2 else piece for number, piece in enumerate(pieces)
    )
