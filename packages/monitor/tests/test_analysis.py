from dataclasses import replace
from typing import Any

import pytest
from testbed import NOW

from mbitools_monitor.analysis import (
    Finding,
    Thresholds,
    analyse,
    cause_of,
    explain_reason,
)
from mbitools_monitor.metrics import cpu_efficiency, memory_efficiency, time_used
from mbitools_monitor.model import Job, Snapshot, Task, WorkflowRun

GIB = 1024**3


def job(number: int = 1, **values: Any) -> Job:
    defaults: dict[str, Any] = {
        "name": "align",
        "state": "COMPLETED",
        "submitted": NOW - 10_000 + number,
        "started": NOW - 9_000,
        "ended": NOW - 5_400,
        "elapsed": 3_600,
        "allocated_cpus": 4,
        "allocated_memory": 16 * GIB,
        "cpu_seconds": 4 * 3_000,
        "max_rss": 12 * GIB,
        "max_rss_tasks": 1,
        "nodes": 1,
        "time_limit": 7_200,
        "from_accounting": True,
    }
    return Job(str(number), str(number), **(defaults | values))


def find(*jobs: Job, runs: list[WorkflowRun] | None = None, **limits: float) -> Any:
    snapshot = Snapshot(NOW, "alice", jobs=list(jobs), workflows=runs or [])
    return analyse(snapshot, Thresholds(**limits))  # type: ignore[arg-type]


def rules(findings: list[Finding]) -> list[str]:
    return [finding.rule for finding in findings]


def test_a_good_job_gives_no_finding() -> None:
    assert find(job()) == []


@pytest.mark.parametrize(
    ("values", "rule", "confidence"),
    [
        ({"state": "OUT_OF_MEMORY"}, "out-of-memory", "confirmed"),
        ({"state": "COMPLETED", "out_of_memory": True}, "out-of-memory", "confirmed"),
        ({"state": "TIMEOUT"}, "time-limit", "confirmed"),
        ({"state": "NODE_FAIL"}, "system-failure", "confirmed"),
        ({"state": "PREEMPTED"}, "system-failure", "confirmed"),
        ({"state": "FAILED", "signal": 9}, "possible-out-of-memory", "low"),
        (
            {"state": "FAILED", "exit_code": 137, "max_rss": 15 * GIB},
            "possible-out-of-memory",
            "medium",
        ),
        ({"state": "FAILED", "exit_code": 127}, "exit-127", "high"),
        ({"state": "FAILED", "exit_code": 126}, "exit-126", "high"),
        ({"state": "FAILED", "signal": 11}, "exit-139", "high"),
        ({"state": "FAILED", "exit_code": 134}, "exit-134", "high"),
        ({"state": "FAILED", "exit_code": 1}, "failed", "confirmed"),
        ({"state": "FAILED"}, "failed", "confirmed"),
    ],
)
def test_each_failure_has_one_cause(
    values: dict[str, Any], rule: str, confidence: str
) -> None:
    (finding,) = find(job(**values))
    assert (finding.rule, finding.confidence) == (rule, confidence)
    assert finding.evidence
    assert finding.explanation
    assert finding.action
    assert finding.jobs == ["1"]


def test_a_possible_lack_of_memory_is_never_called_confirmed() -> None:
    (finding,) = find(job(state="FAILED", signal=9, max_rss=16 * GIB))
    assert "did not confirm" in finding.explanation
    assert "possibly" in finding.title


def test_cancelled_and_unknown_jobs_are_not_failures() -> None:
    assert find(job(state="CANCELLED"), job(2, state="UNKNOWN")) == []
    assert cause_of(job(state="CANCELLED", signal=9)) == ""


def test_equal_failures_are_grouped() -> None:
    failed = [job(n, state="TIMEOUT") for n in range(30)]
    other = job(99, name="other", state="TIMEOUT")
    found = [f for f in find(*failed, other) if f.rule == "time-limit"]
    assert [(f.count, len(f.jobs)) for f in found] == [(30, 20), (1, 1)]


def test_repeated_failures_need_several_submissions() -> None:
    array = [job(n, state="FAILED", submitted=NOW) for n in range(5)]
    assert "repeated-failure" not in rules(find(*array))
    again = [job(n, state="FAILED") for n in range(3)]
    found = [f for f in find(*again, job(9)) if f.rule == "repeated-failure"]
    assert "3 failures in 3 submissions, and 1 successes" in found[0].evidence


def pending(reason: str, hours: float = 1, **values: Any) -> Job:
    submitted = NOW - int(hours * 3600)
    return Job("5", "5", "x", state="PENDING", reason=reason, submitted=submitted)


@pytest.mark.parametrize(
    ("reason", "hours", "expected"),
    [
        ("Priority", 1, []),
        ("Priority", 30, ["long-wait"]),
        ("QOSMaxJobsPerUserLimit", 30, ["long-wait"]),
        ("BeginTime", 300, []),
        ("DependencyNeverSatisfied", 0, ["cannot-start"]),
        ("PartitionTimeLimit", 0, ["cannot-start"]),
        ("JobHeldUser", 0, ["held"]),
        ("", 30, ["long-wait"]),
    ],
)
def test_waiting_jobs(reason: str, hours: float, expected: list[str]) -> None:
    assert rules(find(pending(reason, hours))) == expected


def test_reasons_are_explained() -> None:
    assert "priority" not in explain_reason("Priority").lower()
    assert explain_reason("ReqNodeNotAvail, UnavailableNodes:n[1-3]")
    assert "limit" in explain_reason("AssocGrpCpuLimit")
    assert explain_reason("SomethingNew") == ""


def test_a_job_close_to_its_limit() -> None:
    running = job(state="RUNNING", elapsed=7_000, max_rss=None, cpu_seconds=None)
    assert rules(find(running)) == ["near-time-limit"]
    assert find(replace(running, elapsed=3_600)) == []
    assert find(replace(running, time_limit=None)) == []


def test_idle_cpus_are_judged_on_the_best_job() -> None:
    idle = [job(n, cpu_seconds=3_000) for n in range(3)]
    (finding,) = find(*idle)
    assert (finding.rule, finding.confidence) == ("idle-cpus", "high")
    assert "21% of its 4 CPUs" in finding.evidence
    assert find(*idle, job(9)) == []
    assert find(job(cpu_seconds=100, elapsed=300)) == []  # Too short.
    assert find(job(cpu_seconds=100, allocated_cpus=1)) == []


def test_unused_memory_and_its_margin() -> None:
    (finding,) = find(job(max_rss=2 * GIB))
    assert finding.rule == "unused-memory"
    assert "About 3 GiB" in finding.action
    assert find(job(max_rss=2 * GIB), job(2)) == []
    assert find(job(max_rss=GIB // 2, allocated_memory=2 * GIB)) == []


def test_unused_time() -> None:
    (finding,) = find(job(time_limit=5 * 86_400))
    assert finding.rule == "unused-time"
    assert find(job(time_limit=5 * 86_400), job(2, time_limit=20_000)) == []


def test_idle_gpus_only_when_measured() -> None:
    assert find(job(allocated_gpus=1)) == []
    assert rules(find(job(allocated_gpus=1, gpu_utilization=3))) == ["idle-gpus"]


def test_unusual_duration() -> None:
    usual = [job(n, elapsed=900, cpu_seconds=3_600) for n in range(7)]
    slow = job(9, elapsed=6_000, cpu_seconds=20_000)
    (finding,) = find(*usual, slow)
    assert (finding.rule, finding.jobs) == ("unusual-duration", ["9"])
    assert find(*usual[:3], slow) == []  # Not enough jobs to know what is usual.


def workflow(**values: Any) -> WorkflowRun:
    identity = "snakemake:/w/p/.snakemake/log/a.log"
    return WorkflowRun(identity, "Snakemake", "p", "/w/p", log="/w/a.log", **values)


def test_workflow_findings() -> None:
    failed = Task("1", "sort", "failed", logs=["/w/sort.log"])
    (finding,) = find(runs=[workflow(status="failed", tasks=[failed])])
    assert finding.rule == "workflow-step-failed"
    assert finding.logs == ["/w/sort.log"]
    (finding,) = find(runs=[workflow(status="failed", errors=["bad rule"])])
    assert (finding.rule, finding.evidence) == ("workflow-failed", "bad rule")
    assert rules(find(runs=[workflow()])) == ["workflow-interrupted"]
    assert find(runs=[workflow(status="completed")]) == []


def test_a_step_with_an_explained_job_is_reported_once() -> None:
    run = workflow(status="failed", tasks=[Task("1", "sort", "failed", slurm_id="1")])
    failed = job(state="TIMEOUT", stage="sort", workflow=run.id)
    (finding,) = find(failed, runs=[run])
    assert (finding.rule, finding.subject) == ("time-limit", "rule sort of p")


def test_bottleneck() -> None:
    steps = [Task(str(n), "align", "completed", seconds=3_000) for n in range(3)]
    steps += [Task("8", "sort", "completed", seconds=100)]
    steps += [Task("9", "merge", "completed", seconds=100)]
    (finding,) = find(runs=[workflow(status="completed", tasks=steps)])
    assert finding.rule == "bottleneck"
    assert "98%" in finding.evidence


def test_thresholds_can_be_changed() -> None:
    assert find(pending("Priority", 3), pending_hours=2)
    assert find(job(cpu_seconds=3_000), cpu_efficiency=0.1) == []


def test_serious_findings_come_first() -> None:
    found = find(job(1, cpu_seconds=1), job(2, name="b", state="FAILED"))
    assert [f.severity for f in found] == ["critical", "info"]


@pytest.mark.parametrize(
    ("values", "words"),
    [
        ({"state": "PENDING", "started": None}, "not started"),
        ({"state": "RUNNING"}, "when the job ends"),
        ({"max_rss": None}, "before its memory was measured"),
        ({"max_rss_tasks": 4}, "several tasks"),
        ({"nodes": 2}, "several tasks"),
        ({"allocated_memory": None}, "not known"),
    ],
)
def test_missing_memory_values_have_a_reason(
    values: dict[str, Any], words: str
) -> None:
    metric = memory_efficiency(job(**values))
    assert metric.value is None
    assert words in metric.missing


def test_metrics() -> None:
    assert cpu_efficiency(job()).value == pytest.approx(3_000 / 3_600)
    assert memory_efficiency(job()).value == 0.75
    assert time_used(job()).value == 0.5
    assert cpu_efficiency(job(), "not measured").missing == "usage is not measured"
    assert cpu_efficiency(job(cpu_seconds=None)).value is None
    assert cpu_efficiency(job(cpu_seconds=0)).value == 0
    assert cpu_efficiency(job(cpu_seconds=0, state="TIMEOUT")).value is None
    assert cpu_efficiency(job(allocated_cpus=None)).value is None
    assert cpu_efficiency(job(elapsed=0)).value is None
    assert time_used(job(time_limit=None)).value is None
    assert time_used(job(started=None)).value is None


def test_a_rule_without_its_run_is_grouped_by_directory() -> None:
    jobs = [
        job(n, state="FAILED", exit_code=1, name=f"uuid-{n}", stage="align")
        for n in range(4)
    ]
    for number, item in enumerate(jobs):
        item.work_dir = "/p/one" if number else "/p/two"
    found = {f.subject: f.count for f in analyse(Snapshot(NOW, "alice", jobs=jobs))}
    assert found["rule align of one"] == 3
    assert found["rule align of two"] == 1
