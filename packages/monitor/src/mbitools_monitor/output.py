"""Text and CSV for the terminal. Untrusted names are made safe here."""

import csv
import io
import json
from collections.abc import Iterable, Iterator, Sequence
from typing import Any

from mbitools_monitor.analysis import Finding, cause_of, explain_reason
from mbitools_monitor.history import PastSnapshot, Transition, job_counts
from mbitools_monitor.metrics import Metric, cpu_efficiency, memory_efficiency
from mbitools_monitor.model import Job, Snapshot, WorkflowRun
from mbitools_monitor.report import JOB_COLUMNS, job_record, workflow_record
from mbitools_monitor.units import human_duration, human_size, human_time

WORKFLOW_COLUMNS = (
    "engine name status evidence done total started ended version directory log"
).split()
FINDING_COLUMNS = (
    "severity confidence category rule title subject count evidence action jobs logs"
).split()


def clean(text: object) -> str:
    """Escape control characters, which could change the terminal."""
    return "".join(
        c if c.isprintable() else c.encode("unicode_escape").decode() for c in str(text)
    )


def to_json(content: object) -> str:
    return json.dumps(content, ensure_ascii=False, indent=2)


def _cell(value: object) -> object:
    if isinstance(value, list | tuple):
        value = " ".join(map(str, value))
    # A spreadsheet would run a text that starts like a formula.
    if isinstance(value, str) and value.startswith(("=", "+", "-", "@", "\t", "\r")):
        return f"'{value}"
    return value


def to_csv(columns: Sequence[str], rows: Iterable[dict[str, Any]]) -> str:
    stream = io.StringIO()
    writer = csv.writer(stream, lineterminator="\n")
    writer.writerow(columns)
    writer.writerows([_cell(row[name]) for name in columns] for row in rows)
    return stream.getvalue().rstrip("\n")


def _table(
    heads: Sequence[str], rows: Iterable[Sequence[object]], right: str = ""
) -> Iterator[str]:
    """Align columns. Those in ``right`` hold numbers. The last one can be long."""
    cells = [heads, *([clean(cell) for cell in row] for row in rows)]
    widths = [min(max(len(row[i]) for row in cells), 40) for i in range(len(heads))]
    for row in cells:
        line = [
            text.rjust(width) if name in right.split(",") else text.ljust(width)
            for name, text, width in zip(heads, row, widths, strict=True)
        ]
        yield "  ".join(line).rstrip()


def _percent(metric: Metric) -> str:
    return "-" if metric.value is None else f"{metric.value:.0%}"


def warnings_text(snapshot: Snapshot) -> Iterator[str]:
    for warning in snapshot.warnings:
        yield f"WARNING: {clean(warning)}"


def summary_text(snapshot: Snapshot, findings: list[Finding]) -> str:
    counts = job_counts(snapshot.jobs)
    shown = [f"{count:,} {name}" for name, count in counts.items() if count]
    lines = [
        f"Collected:  {human_time(snapshot.collected_at)}, jobs of the last "
        f"{snapshot.days} days",
        f"Jobs:       {', '.join(shown) or 'none'}",
    ]
    states: dict[str, int] = {}
    for run in snapshot.workflows:
        states[run.status] = states.get(run.status, 0) + 1
    runs = ", ".join(f"{count} {name}" for name, count in sorted(states.items()))
    lines.append(f"Workflows:  {runs or 'none found'}")
    serious = [f for f in findings if f.severity != "info"]
    lines.append(
        f"Problems:   {len(serious)}, and {len(findings) - len(serious)} suggestions"
    )
    for item in serious[:5]:
        lines.append(f"  {item.title}: {clean(item.subject)}{_times(item)}")
    if len(serious) > 5:
        lines.append(f"  ... and {len(serious) - 5} more: mbi-monitor diagnose")
    if snapshot.usage_note:
        lines.append(f"CPU and memory use is {snapshot.usage_note}.")
    return "\n".join([*lines, *warnings_text(snapshot)])


def _times(finding: Finding) -> str:
    return f" ({finding.count:,} times)" if finding.count > 1 else ""


def _job_note(job: Job) -> str:
    if job.group == "pending":
        tasks = f"{job.waiting_tasks:,} tasks; " if job.waiting_tasks else ""
        known = explain_reason(job.reason)
        return f"{tasks}{job.reason}" + (f": {known}" if known else "")
    if job.group == "unknown":
        return job.reason
    if cause := cause_of(job):
        return cause.replace("-", " ") if cause != "failed" else _exit(job)
    return ""


def _exit(job: Job) -> str:
    signal = f", signal {job.signal}" if job.signal else ""
    return f"exit code {job.exit_code}{signal}" if job.exit_code is not None else ""


def jobs_text(snapshot: Snapshot, jobs: list[Job], top: int) -> str:
    note = snapshot.usage_note
    rows = [
        (
            job.id,
            job.label,
            job.state,
            job.partition,
            human_time(job.submitted),
            human_duration(job.elapsed),
            job.allocated_cpus or job.requested_cpus or "-",
            _percent(cpu_efficiency(job, note)),
            human_size(job.allocated_memory or job.requested_memory),
            _percent(memory_efficiency(job, note)),
            _job_note(job),
        )
        for job in jobs[:top]
    ]
    heads = "Job,Name,State,Partition,Submitted,Time,CPUs,Used,Memory,Peak,Note".split(
        ","
    )
    lines = list(_table(heads, rows, "Time,CPUs,Used,Memory,Peak")) if rows else []
    if not rows:
        lines.append("No jobs.")
    if len(jobs) > top:
        lines.append(f"... and {len(jobs) - top:,} more: use --top")
    return "\n".join([*lines, *warnings_text(snapshot)])


def workflows_text(snapshot: Snapshot, top: int) -> str:
    lines: list[str] = []
    for run in snapshot.workflows[:top]:
        lines += [*_run_lines(run), ""]
    if not snapshot.workflows:
        lines += ["No workflow was found. Name its directory with --workflows.", ""]
    if len(snapshot.workflows) > top:
        lines.append(f"... and {len(snapshot.workflows) - top:,} more: use --top")
    return "\n".join([*lines, *warnings_text(snapshot)]).rstrip()


def _run_lines(run: WorkflowRun) -> Iterator[str]:
    total = f" of {run.total:,}" if run.total else ""
    yield f"{run.engine}: {clean(run.name)}"
    yield f"  Status:   {run.status} ({clean(run.evidence)})"
    yield f"  Steps:    {run.done:,}{total} done"
    ended = f", ended {human_time(run.ended)}" if run.ended else ""
    yield f"  Started:  {human_time(run.started)}{ended}"
    if run.log:
        yield f"  Log:      {clean(run.log)}"
    rows = [
        (
            stage["name"],
            stage["done"],
            stage["running"],
            stage["pending"],
            stage["failed"],
            human_duration(stage["seconds"]) if stage["timed"] else "-",
        )
        for stage in workflow_record(run, most=0)["stages"]
    ]
    if rows:
        heads = ("Stage", "Done", "Running", "Waiting", "Failed", "Time")
        for line in _table(heads, rows, "Done,Running,Waiting,Failed,Time"):
            yield f"  {line}"


def findings_text(snapshot: Snapshot, findings: list[Finding], top: int) -> str:
    lines: list[str] = []
    for item in findings[:top]:
        lines += [
            f"[{item.severity}] {item.title}: {clean(item.subject)}{_times(item)}",
            f"  Evidence:   {clean(item.evidence)}",
            f"  Meaning:    {item.explanation}",
            f"  What to do: {item.action}",
            f"  Confidence: {item.confidence}",
        ]
        if item.jobs:
            more = " ..." if item.count > len(item.jobs) else ""
            lines.append(f"  Jobs:       {clean(', '.join(item.jobs))}{more}")
        lines += [f"  Log:        {clean(path)}" for path in item.logs[:3]]
        lines.append("")
    if not findings:
        lines += ["No problem was found in the available information.", ""]
    if len(findings) > top:
        lines.append(f"... and {len(findings) - top:,} more: use --top")
    return "\n".join([*lines, *warnings_text(snapshot)]).rstrip()


def jobs_csv(snapshot: Snapshot, jobs: list[Job]) -> str:
    note = snapshot.usage_note
    return to_csv(JOB_COLUMNS, (job_record(job, note) for job in jobs))


def history_text(snapshots: list[PastSnapshot], transitions: list[Transition]) -> str:
    names = ("running", "pending", "completed", "failed", "cancelled", "unknown")
    heads = ("Collected", *(name.capitalize() for name in names))
    rows = [
        (human_time(s.collected_at), *(s.counts.get(name, 0) for name in names))
        for s in snapshots
    ]
    lines = list(_table(heads, rows, ",".join(heads[1:])))
    return "\n".join([*lines, "", *_transition_lines(transitions)])


def _transition_lines(transitions: list[Transition]) -> Iterator[str]:
    heads = ("Seen", "Job", "Name", "New state")
    rows = [(human_time(t.seen_at), t.job, t.name, t.state) for t in transitions]
    yield from _table(heads, rows)


def transitions_text(transitions: list[Transition]) -> str:
    if not transitions:
        return "This job is not in the history."
    return "\n".join(_transition_lines(transitions))


def runs_text(runs: list[dict[str, Any]]) -> str:
    if not runs:
        return "No workflow run has been saved."
    rows = [
        (
            number,
            human_time(run["started"]),
            run["engine"],
            run["name"],
            run["status"],
            f"{run['done']} of {run['total']}" if run["total"] else run["done"],
            _run_duration(run),
        )
        for number, run in enumerate(runs, 1)
    ]
    heads = ("Run", "Started", "Engine", "Workflow", "Status", "Steps", "Duration")
    return "\n".join(_table(heads, rows, "Run,Steps,Duration"))


def _run_duration(run: dict[str, Any]) -> str:
    if run["started"] is None or run["ended"] is None:
        return "-"
    return human_duration(run["ended"] - run["started"])


def comparison_text(first: dict[str, Any], second: dict[str, Any]) -> str:
    """Compare the average time of each stage in two runs."""
    lines = []
    for label, run in (("First", first), ("Second", second)):
        lines.append(
            f"{label + ':':8}{clean(run['name'])}, {human_time(run['started'])}, "
            f"{run['status']}, {_run_duration(run)}"
        )
    rows = []
    for name in dict.fromkeys([*first["stages"], *second["stages"]]):
        sides = [run["stages"].get(name) for run in (first, second)]
        means = [s["seconds"] / s["timed"] if s and s["timed"] else None for s in sides]
        change = "-"
        if means[0] and means[1] is not None:
            change = f"{means[1] / means[0] - 1:+.0%}"
        rows.append(
            (
                name,
                *(s["timed"] if s else 0 for s in sides),
                *map(human_duration, means),
                change,
            )
        )
    heads = ("Stage", "Steps 1", "Steps 2", "Average 1", "Average 2", "Change")
    return "\n".join([*lines, "", *_table(heads, rows, ",".join(heads[1:]))])
