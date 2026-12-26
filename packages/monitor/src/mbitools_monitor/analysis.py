"""Find problems with fixed rules. Every finding shows the evidence it is based on.

The rules and their limits are explained in docs/monitor/findings.md.
"""

import re
import statistics
from collections import defaultdict
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field, fields

from mbitools_monitor.metrics import cpu_efficiency, memory_efficiency
from mbitools_monitor.model import Job, Snapshot, WorkflowRun
from mbitools_monitor.units import human_duration, human_size

SEVERITIES = ("critical", "warning", "info")
EXAMPLES = 20
_GIB = 1024**3


@dataclass(frozen=True, slots=True)
class Thresholds:
    """Limits of the rules. All of them can be set in the configuration."""

    pending_hours: float = 24
    cpu_efficiency: float = 0.5
    memory_efficiency: float = 0.3
    unused_memory_gib: float = 4
    min_minutes: float = 10  # Shorter jobs are not judged on efficiency.
    time_efficiency: float = 0.1
    near_limit: float = 0.9
    gpu_percent: float = 20
    repeated_failures: int = 3
    unusual_factor: float = 3
    bottleneck_share: float = 0.5

    @classmethod
    def names(cls) -> list[str]:
        return [item.name for item in fields(cls)]


@dataclass(slots=True)
class Finding:
    rule: str
    severity: str
    confidence: str  # "confirmed", "high", "medium" or "low".
    category: str  # "failure", "queue", "resources" or "performance".
    title: str
    subject: str  # The affected job, rule or workflow.
    evidence: str
    explanation: str
    action: str
    count: int = 1
    jobs: list[str] = field(default_factory=list)  # Examples: Job.id.
    workflow: str = ""
    logs: list[str] = field(default_factory=list)


def analyse(snapshot: Snapshot, limits: Thresholds | None = None) -> list[Finding]:
    """Apply every rule. The most serious findings come first."""
    limits = limits or Thresholds()
    note = snapshot.usage_note
    jobs = snapshot.jobs
    # A step whose Slurm job is explained needs no second finding.
    explained = {
        number for job in jobs if cause_of(job) for number in (job.id, job.raw_id)
    }
    findings = [
        *_failures(jobs),
        *_repeated(jobs, limits),
        *_waiting(snapshot, limits),
        *_near_limit(jobs, limits),
        *_resources(jobs, limits, note),
        *_unusual(jobs, limits),
        *_workflows(snapshot.workflows, limits, explained),
    ]
    findings.sort(key=lambda f: (SEVERITIES.index(f.severity), -f.count, f.subject))
    return findings


def _groups(
    jobs: Iterable[Job], key: Callable[[Job], object] | None = None
) -> list[list[Job]]:
    """Jobs that do the same work: the same rule of a workflow, or the same name."""
    found: dict[object, list[Job]] = defaultdict(list)
    for job in jobs:
        found[key(job) if key else _work(job)].append(job)
    return list(found.values())


def _work(job: Job) -> tuple[str, str]:
    if job.stage:
        return (_place(job), job.stage)
    return ("", job.name)


def _place(job: Job) -> str:
    """The directory of a job's workflow, which is the same for all of its runs."""
    if not job.workflow:  # Only the rule is known, because the run was not read.
        return job.work_dir
    engine, _, rest = job.workflow.partition(":")
    return rest.rpartition("/.snakemake/" if engine == "snakemake" else ":")[0]


def _subject(jobs: list[Job]) -> str:
    job = jobs[0]
    if job.stage:
        kind = "process" if job.workflow.startswith("nextflow:") else "rule"
        name = _place(job).rpartition("/")[2]
        return f"{kind} {job.stage}" + (f" of {name}" if name else "")
    return f"job {job.name}" if len(jobs) > 1 else f"job {job.id} ({job.name})"


def _finding(jobs: list[Job], **details: str) -> Finding:
    logs = dict.fromkeys(path for job in jobs for path in job.logs)
    return Finding(
        **details,
        subject=_subject(jobs),
        count=len(jobs),
        jobs=[job.id for job in jobs[:EXAMPLES]],
        workflow=jobs[0].workflow,
        logs=list(logs)[:EXAMPLES],
    )


# Failures. Each failed job is explained by exactly one of these.

_EXIT_CODES = {
    126: (
        "Command could not be executed",
        "The shell found the command, but could not run it.",
        "Check that the program is executable and made for this type of processor.",
    ),
    127: (
        "Command not found",
        "The shell did not find a command.",
        "Load the module or activate the environment inside the job script.",
    ),
    134: (
        "Program aborted",
        "The program stopped itself after an internal error.",
        "Read the end of the log for the failed check.",
    ),
    139: (
        "Segmentation fault",
        "The program accessed memory that it may not use. This is usually a bug, or "
        "an incompatible library or input file.",
        "Try the same input with another version of the program.",
    ),
}
_SYSTEM = {
    "NODE_FAIL": "A compute node failed while the job was running.",
    "BOOT_FAIL": "The compute node could not be started.",
    "LAUNCH_FAILED": "Slurm could not launch the job.",
    "RECONFIG_FAIL": "The compute node could not be prepared.",
    "PREEMPTED": "The job was stopped to make room for a job with a higher priority.",
}


def _cause(job: Job) -> str:
    if job.out_of_memory or job.state == "OUT_OF_MEMORY":
        return "out-of-memory"
    if job.state == "TIMEOUT":
        return "time-limit"
    if job.state in _SYSTEM or job.state == "DEADLINE":
        return "system-failure"
    code, signal = job.exit_code or 0, job.signal or 0
    if signal == 9 or code == 137:
        return "killed"
    if code in _EXIT_CODES or signal in (6, 11):
        return f"exit-{code or 128 + signal}"
    return "failed"


def cause_of(job: Job) -> str:
    """A short name for the reason of a failure, or an empty text."""
    failed = job.group == "failed" or job.out_of_memory
    return _cause(job) if failed else ""


def _failures(jobs: list[Job]) -> Iterable[Finding]:
    failed = [job for job in jobs if cause_of(job)]
    for group in _groups(failed, lambda job: (_work(job), cause_of(job))):
        group.sort(key=lambda job: job.ended or 0, reverse=True)
        yield _explain(cause_of(group[0]), group)


def _explain(cause: str, group: list[Job]) -> Finding:
    job = group[0]
    if cause == "out-of-memory":
        asked = max((j.allocated_memory or j.requested_memory or 0) for j in group)
        evidence = "Slurm recorded an out-of-memory event"
        if asked:
            evidence += f", with {human_size(asked)} allocated"
        return _finding(
            group,
            rule="out-of-memory",
            severity="critical",
            confidence="confirmed",
            category="failure",
            title="Out of memory",
            evidence=evidence,
            explanation="The job used more memory than it had, so it was killed. Slurm "
            "samples memory from time to time, so the recorded maximum can be lower "
            "than what was really used.",
            action="Request more memory, for example 1.5 to 2 times as much, and check "
            "whether the input is larger than usual.",
        )
    if cause == "time-limit":
        return _finding(
            group,
            rule="time-limit",
            severity="critical",
            confidence="confirmed",
            category="failure",
            title="Time limit reached",
            evidence=f"State TIMEOUT after {human_duration(job.elapsed)}, with a limit "
            f"of {human_duration(job.time_limit)}",
            explanation="Slurm stopped the job because its time was over.",
            action="Request more time, or split the work. Check in the log that the "
            "job was making progress and was not stuck.",
        )
    if cause == "system-failure":
        return _finding(
            group,
            rule="system-failure",
            severity="warning",
            confidence="confirmed",
            category="failure",
            title="Stopped by the cluster",
            evidence=f"State {job.state}"
            + (f" on {job.node_list}" if job.node_list else ""),
            explanation=_SYSTEM.get(
                job.state, "The job could not finish before its deadline."
            ),
            action="Submit it again. If it always happens on the same node, tell your "
            "administrators.",
        )
    if cause == "killed":
        return _killed(group)
    code = job.exit_code or 0
    shown = f"Exit code {code}" + (f", signal {job.signal}" if job.signal else "")
    if cause.startswith("exit-"):
        title, explanation, action = _EXIT_CODES[int(cause[5:])]
        return _finding(
            group,
            rule=cause,
            severity="critical",
            confidence="high",
            category="failure",
            title=title,
            evidence=shown,
            explanation=explanation + " A program can also use this code by itself.",
            action=action,
        )
    return _finding(
        group,
        rule="failed",
        severity="critical",
        confidence="confirmed",
        category="failure",
        title="Job failed",
        evidence=shown,
        explanation="The job reported an error. Slurm does not know more: the reason "
        "is usually at the end of the log.",
        action="Read the end of the log.",
    )


def _killed(group: list[Job]) -> Finding:
    job = group[0]
    shares = [
        j.max_rss / j.allocated_memory
        for j in group
        if j.max_rss and j.allocated_memory
    ]
    evidence = "The program was killed (signal 9), without an out-of-memory record"
    if shares:
        evidence += f". Highest measured memory: {max(shares):.0%} of the allocation"
    likely = bool(shares) and max(shares) >= 0.9
    return _finding(
        group,
        rule="possible-out-of-memory",
        severity="critical",
        confidence="medium" if likely else "low",
        category="failure",
        title="Killed, possibly for lack of memory",
        evidence=evidence,
        explanation="Lack of memory is a common reason for this signal, but not the "
        "only one: a person, a program or the node can also send it. Slurm did not "
        "confirm the reason.",
        action="Look for 'Killed' or 'oom' in the log. If you find it, request more "
        f"memory than the current {human_size(job.allocated_memory)}."
        if job.allocated_memory
        else "Look for 'Killed' or 'oom' in the log.",
    )


def _repeated(jobs: list[Job], limits: Thresholds) -> Iterable[Finding]:
    # Tasks of one array fail together, so separate submissions count here.
    for group in _groups(job for job in jobs if job.finished):
        failed = [job for job in group if cause_of(job)]
        times = {job.submitted for job in failed}
        if len(failed) < limits.repeated_failures or len(times) < 2:
            continue
        good = sum(job.group == "completed" for job in group)
        failed.sort(key=lambda job: job.ended or 0, reverse=True)
        causes = ", ".join(sorted({cause_of(job) for job in failed}))
        yield _finding(
            failed,
            rule="repeated-failure",
            severity="warning",
            confidence="high",
            category="failure",
            title="Fails again and again",
            evidence=f"{len(failed)} failures in {len(times)} submissions, and {good} "
            f"successes. Kinds of failure: {causes}",
            explanation="The same work failed several times. Submitting it again "
            "without a change will probably fail too.",
            action="Find the reason of one failure before you submit it again.",
        )


# Waiting jobs.

_NEVER = {
    "DependencyNeverSatisfied": (
        "The job that it depends on did not end as required.",
        "Cancel it, and submit it again after the other job has succeeded.",
    ),
    "BadConstraints": (
        "No node can satisfy the request.",
        "Compare the request with the partition's nodes.",
    ),
    "PartitionTimeLimit": (
        "The requested time is longer than the partition allows.",
        "Request less time, or use another partition.",
    ),
    "PartitionNodeLimit": (
        "The partition does not allow this number of nodes.",
        "Request fewer nodes, or use another partition.",
    ),
    "AccountNotAllowed": (
        "This account may not use the partition.",
        "Use another account or partition.",
    ),
    "InvalidAccount": ("The account is not valid.", "Check the --account option."),
    "InvalidQOS": ("The QOS is not valid.", "Check the --qos option."),
    "PartitionDown": (
        "The partition does not start jobs at the moment.",
        "Look for a maintenance announcement, or use another partition.",
    ),
    "PartitionInactive": (
        "The partition does not accept or start jobs.",
        "Use another partition, or ask your administrators.",
    ),
}
_HELD = {
    "JobHeldUser": "You held the job, or it was submitted with --hold.",
    "JobHeldAdmin": "An administrator, or Slurm itself, holds the job.",
}
_REASONS = {
    "Priority": "Other jobs come first.",
    "Resources": "The job is next, but the resources that it needs are not free.",
    "Dependency": "The job waits for another job.",
    "BeginTime": "The job was submitted to start later.",
    "JobArrayTaskLimit": "The array has reached its own limit of running tasks.",
    "Licenses": "The job waits for a software licence.",
    "ReqNodeNotAvail": "A requested node is not available, or is reserved.",
    "Reservation": "The job waits for its reservation.",
}


def explain_reason(reason: str) -> str:
    """Explain in plain words why a job is waiting."""
    word = re.split(r"[,(\s]", reason.strip("()"))[0]
    if word in _NEVER:
        return _NEVER[word][0]
    if word in _HELD:
        return _HELD[word]
    if word in _REASONS:
        return _REASONS[word]
    if word.startswith(("QOS", "Assoc", "MaxJobs", "MaxCpu", "MaxNode", "MaxMem")):
        return "A limit of your account, user or QOS is reached."
    return ""


def _waiting(snapshot: Snapshot, limits: Thresholds) -> Iterable[Finding]:
    now = snapshot.collected_at
    pending = [job for job in snapshot.jobs if job.group == "pending"]
    for group in _groups(pending, lambda job: (_work(job), job.reason)):
        reason = re.split(r"[,(\s]", group[0].reason.strip("()"))[0]
        waited = max(now - (job.submitted or now) for job in group)
        evidence = f"Slurm's reason is {reason or 'not given'}, waiting for "
        evidence += human_duration(waited)
        if reason in _NEVER:
            explanation, action = _NEVER[reason]
            yield _finding(
                group,
                rule="cannot-start",
                severity="critical",
                confidence="high",
                category="queue",
                title="Will not start as submitted",
                evidence=evidence,
                explanation=explanation,
                action=action,
            )
        elif reason in _HELD:
            yield _finding(
                group,
                rule="held",
                severity="warning",
                confidence="confirmed",
                category="queue",
                title="On hold",
                evidence=evidence,
                explanation=_HELD[reason],
                action="Find out why it is held. It will not start until it is "
                "released.",
            )
        elif waited > limits.pending_hours * 3600 and reason != "BeginTime":
            known = explain_reason(group[0].reason)
            yield _finding(
                group,
                rule="long-wait",
                severity="warning",
                confidence="medium",
                category="queue",
                title="Waiting for a long time",
                evidence=evidence,
                explanation=known or "Slurm gives no more detail.",
                action="Smaller requests for time, memory or CPUs can often start "
                "earlier. A long wait can also be normal on a busy cluster.",
            )


def _near_limit(jobs: list[Job], limits: Thresholds) -> Iterable[Finding]:
    for job in jobs:
        if job.group != "running" or not job.time_limit or job.elapsed is None:
            continue
        if job.elapsed >= limits.near_limit * job.time_limit:
            left = human_duration(job.time_limit - job.elapsed)
            yield _finding(
                [job],
                rule="near-time-limit",
                severity="warning",
                confidence="high",
                category="queue",
                title="Close to its time limit",
                evidence=f"{human_duration(job.elapsed)} of "
                f"{human_duration(job.time_limit)} used, {left} left",
                explanation="Slurm will stop the job when its time is over.",
                action="If it needs more time, ask your administrators whether they "
                "can extend it.",
            )


# Resources. A request must suit the most demanding job of a group.


def _resources(jobs: list[Job], limits: Thresholds, note: str) -> Iterable[Finding]:
    long = [
        job
        for job in jobs
        if job.group == "completed" and (job.elapsed or 0) >= limits.min_minutes * 60
    ]
    for group in _groups(long):
        yield from _idle_cpus(group, limits, note)
        yield from _unused_memory(group, limits, note)
        yield from _unused_time(group, limits)
        yield from _idle_gpus(group, limits)


def _idle_cpus(group: list[Job], limits: Thresholds, note: str) -> Iterable[Finding]:
    used = [
        (value, job)
        for job in group
        if (job.allocated_cpus or 0) > 1
        and (value := cpu_efficiency(job, note).value) is not None
    ]
    if not used or max(used, key=lambda item: item[0])[0] >= limits.cpu_efficiency:
        return
    best, job = max(used, key=lambda item: item[0])
    yield _finding(
        [job for _, job in used],
        rule="idle-cpus",
        severity="info",
        confidence="high" if len(used) >= 3 else "medium",
        category="resources",
        title="Allocated CPUs were mostly idle",
        evidence=f"The best job used {best:.0%} of its {job.allocated_cpus} CPUs, "
        f"about {best * (job.allocated_cpus or 1):.1f} CPUs on average",
        explanation="The program may not use several CPUs, may not know how many it "
        "has, or may wait for files.",
        action="Check that the program's thread option matches the request. If it "
        "does, compare the run time with fewer CPUs.",
    )


def _unused_memory(
    group: list[Job], limits: Thresholds, note: str
) -> Iterable[Finding]:
    used = [
        (value, job)
        for job in group
        if (value := memory_efficiency(job, note).value) is not None
    ]
    if not used:
        return
    best, _ = max(used, key=lambda item: item[0])
    peak = max(job.max_rss or 0 for _, job in used)
    unused = min((job.allocated_memory or 0) - (job.max_rss or 0) for _, job in used)
    if best >= limits.memory_efficiency or unused < limits.unused_memory_gib * _GIB:
        return
    largest = max(job.allocated_memory or 0 for _, job in used)
    # Memory is only sampled, so the suggestion has a margin of one half.
    suggested = max(1, -(-peak * 3 // (2 * _GIB)))
    yield _finding(
        [job for _, job in used],
        rule="unused-memory",
        severity="info",
        confidence="high" if len(used) >= 3 else "medium",
        category="resources",
        title="Much more memory than needed",
        evidence=f"The highest measured use was {human_size(peak)}, with "
        f"{human_size(largest)} allocated",
        explanation="Memory that is reserved but unused can make jobs wait longer, "
        "and nobody else can use it.",
        action=f"About {suggested} GiB would leave a margin of 50% above the highest "
        "measured use. Larger inputs can need more.",
    )


def _unused_time(group: list[Job], limits: Thresholds) -> Iterable[Finding]:
    limited = [job for job in group if (job.time_limit or 0) >= 4 * 3600]
    if not limited:
        return

    def share(job: Job) -> float:
        return (job.elapsed or 0) / (job.time_limit or 1)

    job = max(limited, key=share)
    if share(job) >= limits.time_efficiency:
        return
    yield _finding(
        limited,
        rule="unused-time",
        severity="info",
        confidence="high" if len(limited) >= 3 else "medium",
        category="resources",
        title="Much more time than needed",
        evidence=f"The longest job needed {human_duration(job.elapsed)} of "
        f"{human_duration(job.time_limit)}",
        explanation="Short jobs can often start earlier, in gaps between other jobs.",
        action="Request less time, with a margin for larger inputs.",
    )


def _idle_gpus(group: list[Job], limits: Thresholds) -> Iterable[Finding]:
    used = [job for job in group if job.gpu_utilization is not None]
    if not used:
        return
    best = max(job.gpu_utilization or 0 for job in used)
    if best < limits.gpu_percent:
        yield _finding(
            used,
            rule="idle-gpus",
            severity="warning",
            confidence="medium",
            category="resources",
            title="Allocated GPUs were mostly idle",
            evidence=f"The highest recorded use was {best:.0f}%",
            explanation="The program may run on the CPU, or wait for data.",
            action="Check in the log that the program found the GPU.",
        )


# Performance.


def _unusual(jobs: list[Job], limits: Thresholds) -> Iterable[Finding]:
    for group in _groups(job for job in jobs if job.group == "completed"):
        times = [job.elapsed for job in group if job.elapsed is not None]
        if len(times) < 6:
            continue
        median = statistics.median(times)
        slow = [
            job
            for job in group
            if (job.elapsed or 0) > limits.unusual_factor * median
            and (job.elapsed or 0) - median > 600
        ]
        if not slow or len(slow) > len(times) / 4:
            continue
        slow.sort(key=lambda job: job.elapsed or 0, reverse=True)
        yield _finding(
            slow,
            rule="unusual-duration",
            severity="info",
            confidence="medium",
            category="performance",
            title="Took much longer than usual",
            evidence=f"The longest needed {human_duration(slow[0].elapsed)}, and the "
            f"median of {len(times)} jobs is {human_duration(median)}",
            explanation="A larger input, a busy node or slow storage can be the "
            "reason.",
            action="Compare the inputs and the nodes of these jobs with the others.",
        )


def _workflows(
    runs: list[WorkflowRun], limits: Thresholds, explained: set[str]
) -> Iterable[Finding]:
    for run in runs:
        failures = [task for task in run.tasks if task.state == "failed"]
        failed = [task for task in failures if task.slurm_id not in explained]
        subject = f"{run.engine} workflow {run.name}"
        if failed:
            stages = sorted({task.stage for task in failed})
            logs = dict.fromkeys(path for task in failed for path in task.logs)
            yield Finding(
                rule="workflow-step-failed",
                severity="critical" if run.status != "completed" else "info",
                confidence="confirmed",
                category="failure",
                title="Workflow steps failed",
                evidence=f"{len(failed)} failed steps in: {', '.join(stages)}. The "
                f"workflow is {run.status}",
                explanation="Steps that need their results cannot run.",
                action="Read the logs of the failed steps. Both engines can continue "
                "without repeating finished steps.",
                count=len(failed),
                jobs=[task.slurm_id for task in failed if task.slurm_id][:EXAMPLES],
                logs=list(logs)[:EXAMPLES],
                subject=subject,
                workflow=run.id,
            )
        elif run.status == "failed" and not failures:
            yield Finding(
                rule="workflow-failed",
                severity="critical",
                confidence="confirmed",
                category="failure",
                title="Workflow failed",
                evidence="; ".join(run.errors[:3]) or run.evidence,
                explanation="The workflow stopped without a failed step, for example "
                "because of an error in its files.",
                action="Read the workflow's log.",
                logs=[run.log] if run.log else [],
                subject=subject,
                workflow=run.id,
            )
        elif run.status == "unknown" and run.log:
            yield Finding(
                rule="workflow-interrupted",
                severity="warning",
                confidence="medium",
                category="failure",
                title="Workflow probably interrupted",
                evidence=run.evidence,
                explanation="The engine may have been killed, for example when a "
                "session was closed. It can also run on another computer and wait.",
                action="Check whether it is still running. Start it inside a job, tmux "
                "or screen, so that it survives a lost connection.",
                logs=[run.log],
                subject=subject,
                workflow=run.id,
            )
        yield from _bottleneck(run, limits)


def _bottleneck(run: WorkflowRun, limits: Thresholds) -> Iterable[Finding]:
    times: dict[str, list[float]] = defaultdict(list)
    for task in run.tasks:
        if task.state == "completed" and task.seconds and not task.cached:
            times[task.stage].append(task.seconds)
    total = sum(sum(values) for values in times.values())
    if len(times) < 3 or total < 1800:
        return
    stage, values = max(times.items(), key=lambda item: sum(item[1]))
    share = sum(values) / total
    if share < limits.bottleneck_share:
        return
    yield Finding(
        rule="bottleneck",
        severity="info",
        confidence="medium",
        category="performance",
        title="One stage takes most of the time",
        evidence=f"{stage} used {human_duration(sum(values))} in {len(values)} steps, "
        f"{share:.0%} of the time of all finished steps",
        explanation="This adds up all steps, which can run at the same time. It shows "
        "where work is spent, and not always what makes the workflow wait.",
        action="Look at this stage first if you want to make the workflow faster.",
        count=len(values),
        subject=f"{run.engine} workflow {run.name}",
        workflow=run.id,
    )
