import os
import time

import pytest
from testbed import NOW, Cluster, recorded

from mbitools_monitor import commands
from mbitools_monitor.commands import CommandError, run
from mbitools_monitor.model import Job
from mbitools_monitor.slurm import (
    SEPARATOR,
    Slurm,
    SlurmData,
    accounting_fields,
    merge,
    read_accounting,
    read_partitions,
    read_queue,
    split_rows,
)

SLURM_FIELDS = accounting_fields(recorded("slurm/sacct_helpformat.txt"))


RECORDED_UID = 30033  # Of alice, who cancelled job 10 in the recording.


def collect(timeout: float = 20, uid: int | None = None) -> SlurmData:
    return Slurm("alice", os.getuid() if uid is None else uid, 7, timeout).collect()


def by_id(data: SlurmData) -> dict[str, Job]:
    return {job.id: job for job in data.jobs}


def sacct_row(**values: str) -> str:
    row = {
        "JobID": "9",
        "JobIDRaw": "9",
        "User": "alice",
        "State": "COMPLETED",
        "Submit": str(NOW - 100),
        "Start": str(NOW - 90),
        "End": str(NOW - 10),
        "ElapsedRaw": "80",
        "JobName": "job",
    } | values
    return SEPARATOR.join(row.get(name, "") for name in SLURM_FIELDS)


def test_every_kind_of_job(cluster: Cluster) -> None:
    data = collect(uid=RECORDED_UID + 1)
    jobs = by_id(data)
    assert data.warnings == []
    assert data.cluster == "validation"
    assert all(item.available for item in data.capabilities)
    assert jobs["1"].state == "COMPLETED"
    assert jobs["1"].allocated_cpus == 2
    assert jobs["1"].max_rss is not None
    assert jobs["1"].cpu_seconds is not None
    assert (jobs["2"].state, jobs["2"].exit_code) == ("FAILED", 2)
    assert jobs["2"].logs == [str(cluster.home / "proj" / "slurm-2.out")]
    assert jobs["3"].exit_code == 127
    assert jobs["4"].out_of_memory
    assert jobs["4"].signal is None  # Slurm's 125 is not a signal.
    assert jobs["5_3"].group == "failed"
    assert jobs["10"].cancelled_by == "another user or an administrator"
    assert by_id(collect(uid=RECORDED_UID))["10"].cancelled_by == "you"
    assert jobs["59"].group == "running"
    assert jobs["59"].time_limit == 240
    assert jobs["59"].cpu_seconds is None
    held = jobs["60"]
    assert (held.group, held.reason, held.elapsed) == ("pending", "JobHeldUser", None)
    assert jobs["72"].dependency.startswith("afterok:60")
    assert (jobs["71_[1-9%2]"].waiting_tasks, jobs["71_[1-9%2]"].logs) == (9, [])
    assert [part.name for part in data.partitions] == ["main", "short"]


def test_other_users_are_dropped() -> None:
    text = recorded("slurm/squeue.txt").replace("alice", "bob", 1)
    jobs, bad = read_queue(text, "alice")
    assert bad == 0
    assert "66" not in {job.id for job in jobs}
    assert read_accounting(sacct_row(User="bob"), SLURM_FIELDS, "alice") == ([], 0)


def test_damaged_output_is_counted_and_the_rest_is_kept() -> None:
    text = f"{sacct_row(JobIDRaw='1')}\ncut{SEPARATOR}line\n"
    jobs, bad = read_accounting(text, SLURM_FIELDS, "alice")
    assert ([job.raw_id for job in jobs], bad) == (["1"], 1)
    assert read_queue("garbage\n" * 50, "alice") == ([], 1)
    assert read_accounting("", SLURM_FIELDS, "alice") == ([], 0)


def test_a_field_can_contain_line_breaks() -> None:
    row = f"a{SEPARATOR}two\nlines{SEPARATOR}c"
    assert split_rows(f"{row}\n{row}\n", 3) == ([["a", "two\nlines", "c"]] * 2, 0)


def test_a_cut_row_does_not_spoil_the_next_one() -> None:
    text = SEPARATOR.join("ab") + "\n" + SEPARATOR.join("xyz") + "\n"
    assert split_rows(text, 3) == ([["x", "y", "z"]], 1)


@pytest.mark.parametrize(
    ("memory", "cpus", "nodes", "expected"),
    [
        ("4Gn", "2", "3", 12),
        ("4Gc", "2", "3", 8),
        ("4G", "2", "3", 4),
        ("0n", "", "", None),
    ],
)
def test_memory_requests_of_older_versions(
    memory: str, cpus: str, nodes: str, expected: int | None
) -> None:
    row = sacct_row(ReqMem=memory, ReqCPUS=cpus, NNodes=nodes)
    job = read_accounting(row, SLURM_FIELDS, "alice")[0][0]
    assert job.requested_memory == (expected and expected * 1024**3)


def test_steps_give_the_measured_values() -> None:
    text = "\n".join(
        [
            sacct_row(ExitCode="0:0", TotalCPU="01:00.5"),
            sacct_row(JobIDRaw="9.batch", MaxRSS="0", NTasks="1"),
            sacct_row(
                JobIDRaw="9.0",
                MaxRSS="2048K",
                NTasks="4",
                State="OUT_OF_MEMORY",
                TRESUsageInAve="cpu=1,gres/gpuutil=37",
            ),
            sacct_row(JobIDRaw="8.0", MaxRSS="9G"),  # Its job is not listed.
        ]
    )
    (job,), _ = read_accounting(text, SLURM_FIELDS, "alice")
    assert (job.max_rss, job.max_rss_tasks) == (2 * 1024**2, 4)
    assert (job.cpu_seconds, job.gpu_utilization) == (60.5, 37)
    assert job.out_of_memory
    assert job.state == "COMPLETED"


def test_a_zero_maximum_is_not_a_measurement() -> None:
    text = f"{sacct_row()}\n{sacct_row(JobIDRaw='9.batch', MaxRSS='0')}"
    assert read_accounting(text, SLURM_FIELDS, "alice")[0][0].max_rss is None


def test_log_paths_come_from_the_command_but_it_is_not_kept() -> None:
    line = "sbatch --export=PASSWORD=hunter2 -o logs/%x-%j.txt run.sh -o out.txt"
    row = sacct_row(SubmitLine=line, WorkDir="/work", StdOut="", StdErr="")
    job = read_accounting(row, SLURM_FIELDS, "alice")[0][0]
    assert job.logs == ["/work/logs/job-9.txt"]
    assert "hunter2" not in repr(job)


def test_older_versions_without_some_fields() -> None:
    names = accounting_fields("JobID JobIDRaw User State Submit JobName")
    row = SEPARATOR.join(["9", "9", "alice", "TIMEOUT", str(NOW), "x"])
    values = dict(zip(names, row.split(SEPARATOR), strict=True))
    assert values["JobName"] == "x"
    job = read_accounting(row, names, "alice")[0][0]
    assert (job.group, job.max_rss, job.time_limit) == ("failed", None, None)
    with pytest.raises(CommandError, match="JobIDRaw"):
        accounting_fields("JobID User State Submit")


def test_the_queue_is_newer_than_the_history() -> None:
    old = Job("1", "1", state="PENDING", submitted=NOW - 50, from_accounting=True)
    live = Job("1", "1", state="RUNNING", submitted=NOW - 50, in_queue=True)
    (job,) = merge([live], [old], asked=NOW)
    assert (job.state, job.in_queue, job.from_accounting) == ("RUNNING", True, True)


def test_a_job_that_ends_between_two_commands() -> None:
    done = Job("1", "1", state="FAILED", exit_code=1, reason="NonZeroExitCode")
    live = Job("1", "1", state="RUNNING", reason="None", in_queue=True)
    (job,) = merge([live], [done], asked=NOW)
    assert (job.state, job.exit_code, job.in_queue) == ("FAILED", 1, False)
    assert job.reason == "NonZeroExitCode"


def test_old_unfinished_records_are_not_shown_as_running() -> None:
    lost = Job("1", "1", state="RUNNING", started=NOW - 9000)
    vanished = Job("2", "2", state="PENDING", submitted=NOW - 9000)
    new = Job("3", "3", state="RUNNING", started=NOW - 5)
    jobs = merge([], [lost, vanished, new], asked=NOW)
    assert [(job.id, job.state) for job in jobs] == [("1", "UNKNOWN"), ("3", "RUNNING")]


def test_partitions() -> None:
    rows = [
        ["a", "up", "1-00:00:00", "3", "idle"],
        ["a", "up", "1-00:00:00", "1", "down*"],
    ]
    text = "\n".join(SEPARATOR.join(row) for row in rows)
    (part,) = read_partitions(text)
    assert (part.time_limit, part.node_states) == (86400, {"idle": 3, "down": 1})


def test_without_accounting(cluster: Cluster) -> None:
    text = "AccountingStorageType = accounting_storage/none"
    cluster.answer("scontrol", f"echo '{text}'")
    data = collect()
    assert not any("sacct" in call for call in cluster.calls)
    assert "keeps no job history" in str(data.capabilities)
    assert "cannot be read" in data.usage_note
    assert data.warnings == []  # It is how the cluster is, and not a problem.
    assert by_id(data)["59"].group == "running"


def test_without_measurements(cluster: Cluster) -> None:
    cluster.answer("scontrol", "echo 'JobAcctGatherType = jobacct_gather/none'")
    assert "does not measure" in collect().usage_note


def test_missing_commands(cluster: Cluster) -> None:
    cluster.remove("sacct", "sinfo", "scontrol")
    data = collect()
    assert len(data.jobs) == len(recorded("slurm/squeue.txt").splitlines())
    assert data.warnings == []


@pytest.mark.parametrize(
    ("script", "words"),
    [
        ("echo 'Access denied' >&2; exit 1", "Access denied"),
        ("exit 4", "status 4"),
        ("sleep 5", "no answer in 0.2 seconds"),
    ],
)
def test_commands_that_fail(cluster: Cluster, script: str, words: str) -> None:
    cluster.answer("sacct", script)
    data = collect(timeout=0.2 if "sleep" in script else 20)
    assert any(words in warning for warning in data.warnings)
    assert by_id(data)["59"].group == "running"


def test_the_rule_is_known_without_the_workflow_log(cluster: Cluster) -> None:
    jobs = [job for job in collect().jobs if "/w9" in job.work_dir and job.stage]
    assert {job.stage for job in jobs} >= {"trim", "align"}
    assert all(not job.workflow for job in jobs)  # No Snakemake log was read here.


def test_a_silent_controller_is_asked_once(cluster: Cluster) -> None:
    for name in ("scontrol", "squeue", "sinfo"):
        cluster.answer(name, "sleep 5")
    data = collect(timeout=0.5)
    assert len([call for call in cluster.calls if "sacct" not in call]) == 1
    assert len(data.warnings) == 3
    assert by_id(data)["2"].group == "failed"  # The history is another service.


def test_a_command_that_may_not_be_run(cluster: Cluster) -> None:
    (cluster.commands / "sacct").chmod(0o644)
    (warning,) = collect().warnings
    assert "may not be run" in warning


def test_an_older_squeue_without_the_second_format(cluster: Cluster) -> None:
    text = f"cat {cluster.output('squeue')}"
    cluster.answer("squeue", f'case "$*" in *" -O "*) exit 1;; *) {text};; esac')
    data = collect()
    assert data.warnings == []
    assert by_id(data)["59"].group == "running"


def test_only_queries_can_be_run(monkeypatch: pytest.MonkeyPatch) -> None:
    def forbidden(*_: object, **__: object) -> None:
        raise AssertionError("a process was started")

    monkeypatch.setattr("subprocess.run", forbidden)
    for command in (
        ["scancel", "1"],
        ["sbatch", "x"],
        ["scontrol", "update", "job=1"],
        ["scontrol", "requeue", "1"],
        ["sh", "-c", "true"],
    ):
        with pytest.raises(ValueError, match="not an allowed command"):
            run(command, 1)


def test_personal_settings_do_not_change_the_output(
    cluster: Cluster, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("SQUEUE_FORMAT", "%i")
    monkeypatch.setenv("SLURM_TIME_FORMAT", "relative")
    monkeypatch.setenv("SLURM_CONF", "/etc/slurm/other.conf")
    names = "$SQUEUE_FORMAT,$SLURM_TIME_FORMAT,$SLURM_CONF"
    cluster.answer("squeue", f"echo {names}")
    assert commands.run(["squeue"], 5) == ",%s,/etc/slurm/other.conf\n"


def test_few_and_limited_questions(cluster: Cluster) -> None:
    collect()
    calls = [call.partition(" ")[2] for call in cluster.calls]
    assert len(calls) == 6
    for call in cluster.calls:
        name = call.split()[0].rpartition("/")[2]
        if name == "squeue" or "--format" in call:
            assert "--user=alice" in call
            assert "--allusers" not in call


def test_thousands_of_jobs_are_read_quickly() -> None:
    rows = []
    for number in range(20_000):
        rows.append(sacct_row(JobID=str(number), JobIDRaw=str(number)))
        rows.append(sacct_row(JobIDRaw=f"{number}.batch", MaxRSS="5M", NTasks="1"))
    start = time.perf_counter()
    jobs, bad = read_accounting("\n".join(rows), SLURM_FIELDS, "alice")
    assert (len(jobs), bad) == (20_000, 0)
    assert time.perf_counter() - start < 20


@pytest.mark.parametrize(
    "options",
    [
        "--output=/p/%j.log",
        "--output /p/%j.log",
        "-o /p/%j.log",
        "-o/p/%j.log",
        "-c 2 -e '/p/%j.log' -o /p/fixed.log",
        "--output `/p/%j.log`",
        "-o /p/%j.log --wrap=run -o /p/other-%j.log",
    ],
)
def test_log_options_of_sbatch(options: str) -> None:
    row = sacct_row(SubmitLine=f"sbatch {options} job.sh", WorkDir="/p")
    (job,) = read_accounting(row, SLURM_FIELDS, "alice")[0]
    assert job.logs == ["/p/9.log"]


def test_long_command_lines_are_fast() -> None:
    files = " ".join(f"'/p/data/sample-{n}.bam'" for n in range(2_000))
    line = f"sbatch -o /p/%j.log --wrap=snakemake --wait-for-files {files}"
    rows = [sacct_row(JobIDRaw=str(n), SubmitLine=line) for n in range(300)]
    start = time.process_time()
    jobs, _ = read_accounting("\n".join(rows), SLURM_FIELDS, "alice")
    assert len(jobs) == 300
    assert time.process_time() - start < 2  # Splitting it in words took much longer.
