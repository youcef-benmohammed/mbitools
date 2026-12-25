"""Efficiency figures. Each one is a value, or the reason why there is none."""

from dataclasses import dataclass

from mbitools_monitor.model import Job

NOT_STARTED = "the job has not started"
STILL_RUNNING = "Slurm records usage when the job ends"
NO_USAGE = "Slurm recorded no usage for this job"
TOO_SHORT = "the job ended before its memory was measured"
SEVERAL_TASKS = "Slurm records only the largest of several tasks"
NO_REQUEST = "the allocated amount is not known"


@dataclass(frozen=True, slots=True)
class Metric:
    """``value`` is a share between 0 and 1, and can be slightly above 1."""

    value: float | None
    missing: str = ""


def _not_measured(job: Job, note: str) -> str:
    if job.group == "pending" or job.started is None:
        return NOT_STARTED
    if note:
        return f"usage is {note}"
    return "" if job.finished else STILL_RUNNING


def cpu_efficiency(job: Job, note: str = "") -> Metric:
    """CPU time divided by the time that all allocated CPUs were reserved."""
    if missing := _not_measured(job, note):
        return Metric(None, missing)
    # Slurm can lose the CPU time of a job that was killed, and then records zero.
    lost = not job.cpu_seconds and job.group != "completed"
    if job.cpu_seconds is None or lost or not job.elapsed:
        return Metric(None, NO_USAGE)
    if not job.allocated_cpus:
        return Metric(None, NO_REQUEST)
    return Metric(job.cpu_seconds / (job.elapsed * job.allocated_cpus))


def memory_efficiency(job: Job, note: str = "") -> Metric:
    """Highest measured memory divided by the allocated memory."""
    if missing := _not_measured(job, note):
        return Metric(None, missing)
    if job.max_rss is None:
        return Metric(None, TOO_SHORT if job.from_accounting else NO_USAGE)
    if not job.allocated_memory:
        return Metric(None, NO_REQUEST)
    if (job.max_rss_tasks or 1) > 1 or (job.nodes or 1) > 1:
        return Metric(None, SEVERAL_TASKS)
    return Metric(job.max_rss / job.allocated_memory)


def time_used(job: Job) -> Metric:
    """Elapsed time divided by the time limit."""
    if job.elapsed is None or job.started is None:
        return Metric(None, NOT_STARTED)
    if not job.time_limit:
        return Metric(None, "no time limit is known")
    return Metric(job.elapsed / job.time_limit)
