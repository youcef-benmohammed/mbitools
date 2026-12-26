import os
from pathlib import Path

import pytest
from testbed import DATA, NOW, SECRET, Cluster, place

from mbitools_monitor import nextflow, snakemake
from mbitools_monitor.discovery import MAX_DIRECTORIES, Workflows, running_engines
from mbitools_monitor.files import NotReadable, own_lines
from mbitools_monitor.model import Job, Task, WorkflowRun

UID = os.getuid()


def read(name: str) -> WorkflowRun:
    path = DATA / "snakemake" / f"{name}.log"
    run = snakemake.read_log(path, Path("/work/project"), UID)
    assert run is not None
    return run


def tasks(run: WorkflowRun) -> dict[str, Task]:
    return {f"{task.stage} {task.label}".strip(): task for task in run.tasks}


@pytest.mark.parametrize("version", ["7.32.4", "8.30.0", "9.27.2"])
def test_a_failed_run_of_each_version(version: str) -> None:
    run = read(f"{version}-failed")
    assert (run.status, run.done, run.total) == ("failed", 5, 8)
    assert run.expected == {"trim": 3, "align": 3, "merge": 1, "all": 1}
    found = tasks(run)
    assert len(found) == 6
    failed = found["align s=s2"]
    assert failed.state == "failed"
    assert failed.slurm_id.isdigit()
    assert failed.logs[0] == "/work/project/logs/align_s2.log"
    good = [task for task in run.tasks if task is not failed]
    assert all(task.state == "completed" and task.slurm_id for task in good)
    assert "mem_mb" in failed.resources


def test_the_number_of_each_attempt_is_kept() -> None:
    failed = tasks(read("8.30.0-failed"))["align s=s2"]
    assert failed.attempts == 2
    assert len(failed.earlier_ids) == 1
    assert failed.slurm_id not in failed.earlier_ids


def test_other_endings() -> None:
    assert read("9.27.2-completed").status == "completed"
    assert read("9.27.2-completed").version == "9.27.2"
    nothing = read("9.27.2-nothing")
    assert (nothing.status, nothing.total) == ("completed", 0)
    killed = read("9.27.2-killed")
    assert (killed.status, killed.done) == ("unknown", 3)
    assert "no ending" in killed.evidence


def log(tmp_path: Path, text: str) -> WorkflowRun | None:
    path = tmp_path / "2026-12-25T120000.000000.snakemake.log"
    path.write_text(text)
    return snakemake.read_log(path, tmp_path, UID)


def test_a_dry_run_is_left_out(tmp_path: Path) -> None:
    assert log(tmp_path, "Job stats:\n\nThis was a dry-run (flag -n).\n") is None


def test_strange_logs_do_not_stop_the_reader(tmp_path: Path) -> None:
    text = (
        "Job stats:\nnot a table\n\n[Xxx Yyy 99 99:99:99 9999]\nrule a:\n"
        "    jobid: x\n\nFinished job 7.\n3 of 2 steps (1%) done\n\x00\xff\n"
        "Submitted job 9 with external jobid ''.\nError in rule b:\n    jobid: 4\n"
    )
    run = log(tmp_path, text)
    assert run is not None
    assert (run.status, run.started) == ("unknown", NOW - NOW % 86400 + 43200)
    assert [(task.stage, task.state) for task in run.tasks] == [("b", "failed")]


def test_checkpoints_groups_and_stopped_runs(tmp_path: Path) -> None:
    text = (
        "[Fri Dec 25 12:00:01 2026]\ncheckpoint split:\n    jobid: 1\n\n"
        "[Fri Dec 25 12:00:09 2026]\nFinished job 1.\n1 of 3 steps (33%) done\n"
        "Terminating processes on user request, this might take some time.\n"
    )
    run = log(tmp_path, text)
    assert run is not None
    assert run.status == "cancelled"
    assert (run.tasks[0].stage, run.tasks[0].seconds) == ("split", 8)


def test_workflow_errors_without_a_failed_rule(tmp_path: Path) -> None:
    run = log(tmp_path, "WorkflowError:\nCannot lock directory\n")
    assert run is not None
    assert (run.status, run.errors) == ("failed", ["Cannot lock directory"])


def test_nextflow_runs(cluster: Cluster) -> None:
    directory = cluster.home / "nf"
    runs, problems = nextflow.read_runs(directory, UID, since=0, most=10)
    assert problems == []
    failed, resumed = runs
    assert (failed.name, failed.status) == ("main.nf [focused_fermat]", "failed")
    assert (resumed.status, resumed.version) == ("completed", "25.10.2")
    bad = tasks(failed)["ALIGN s2"]
    # Nextflow itself calls this task COMPLETED.
    assert (bad.state, bad.exit_code, bad.seconds) == ("failed", 3, 3)
    assert bad.slurm_id == "28"
    assert bad.logs[0].endswith(".command.log")
    assert tasks(failed)["ALIGN s3"].state == "cancelled"
    assert [task.cached for task in resumed.tasks].count(True) == 4
    assert SECRET not in repr(runs)


def test_nextflow_without_its_log(cluster: Cluster) -> None:
    (cluster.home / "nf" / ".nextflow.log").unlink()
    runs, _ = nextflow.read_runs(cluster.home / "nf", UID, since=0, most=10)
    assert all(run.tasks == [] for run in runs)
    assert "tasks are not known" in runs[0].evidence


@pytest.mark.parametrize(
    ("command", "name"),
    [
        ("nextflow run nf-core/rnaseq --token X", "rnaseq"),
        ("nextflow -bg run -profile secret main.nf", "main.nf"),
        ("nextflow run https://example.org/lab/pipe -r 1", "pipe"),
        ("nextflow run 'broken --password=X", "pipeline"),
        ("nextflow run --password=X", "pipeline"),
        ("nextflow run https://user:pass@example.org/x", "pipeline"),
    ],
)
def test_only_the_pipeline_name_is_taken(command: str, name: str) -> None:
    assert nextflow._pipeline(command) == name


def test_damaged_nextflow_history(tmp_path: Path) -> None:
    path = tmp_path / ".nextflow" / "history"
    path.parent.mkdir()
    path.write_text("one\ntwo\tthree\nbad\t-\tname\t-\trev\tid\tnextflow run a.nf\n")
    (run,), _ = nextflow.read_runs(tmp_path, UID, since=0, most=5)
    assert (run.started, run.status) == (None, "unknown")


def collect(cluster: Cluster, jobs: list[Job] | None = None) -> dict[str, WorkflowRun]:
    names = ("w7", "w8", "w9", "wk", "nf")
    places = [cluster.home / name for name in names]
    data = Workflows(UID, 7, 10).collect(places, jobs or [])
    assert data.warnings == []
    return {f"{Path(r.directory).name} {r.started}": r for r in data.runs}


def test_every_workflow_is_found_once(cluster: Cluster) -> None:
    assert len(collect(cluster)) == 9


def test_jobs_give_times_and_states(cluster: Cluster) -> None:
    job = Job("33", "33", state="FAILED", elapsed=77, max_rss=5, exit_code=1)
    runs = collect(cluster, [job])
    (failed,) = [r for r in runs.values() if r.directory.endswith("w7")]
    task = tasks(failed)["align s=s2"]
    assert (task.seconds, task.max_rss, task.exit_code) == (77, 5, 1)
    assert (job.stage, job.workflow) == ("align", failed.id)
    assert job.logs == task.logs


def test_a_reused_job_number_is_not_linked(cluster: Cluster) -> None:
    job = Job("33", "33", state="FAILED", submitted=NOW - 10 * 86400)
    collect(cluster, [job])
    assert job.stage == ""


def test_an_open_run_is_running_only_with_evidence(
    cluster: Cluster, monkeypatch: pytest.MonkeyPatch
) -> None:
    def status() -> tuple[str, str]:
        (run,) = [r for r in collect(cluster).values() if r.directory.endswith("wk")]
        return run.status, run.evidence

    assert status()[0] == "unknown"
    here = {"Snakemake": {str(cluster.home / "wk")}, "Nextflow": set()}
    monkeypatch.setattr("mbitools_monitor.discovery.running_engines", lambda _: here)
    assert status() == ("running", "its process is running on this computer")


def test_a_run_with_queued_jobs_is_running(tmp_path: Path) -> None:
    text = (
        "rule a:\n    jobid: 1\n\n"
        "Job 1 has been submitted with SLURM jobid 5 (log: /x/5.log).\n"
    )
    target = tmp_path / ".snakemake" / "log" / "2026-12-25T120000.0.snakemake.log"
    target.parent.mkdir(parents=True)
    target.write_text(text)
    os.utime(target, (NOW - 5000, NOW - 5000))
    job = Job("5", "5", state="PENDING", submitted=NOW - 5000)
    (run,) = Workflows(UID, 7, 10).collect([tmp_path], [job]).runs
    assert (run.status, run.tasks[0].state) == ("running", "pending")


def test_directories_of_jobs_and_their_parents_are_checked(cluster: Cluster) -> None:
    job = Job("1", "1", work_dir=str(cluster.home / "nf" / "work" / "ab" / "cdef"))
    data = Workflows(UID, 7, 10).collect([], [job])
    assert {run.engine for run in data.runs} == {"Nextflow"}


def test_old_runs_are_left_out(cluster: Cluster) -> None:
    for path in (cluster.home / "w7").rglob("*.log"):
        os.utime(path, (NOW - 30 * 86400, NOW - 30 * 86400))
    assert Workflows(UID, 7, 10).collect([cluster.home / "w7"], []).runs == []


def test_unchanged_logs_are_read_once(
    cluster: Cluster, monkeypatch: pytest.MonkeyPatch
) -> None:
    workflows = Workflows(UID, 7, 10)
    first = workflows.collect([cluster.home / "w7"], []).runs
    monkeypatch.setattr(snakemake, "read_log", None)
    assert workflows.collect([cluster.home / "w7"], []).runs == first


def test_the_number_of_directories_is_limited(tmp_path: Path) -> None:
    places = [tmp_path / str(number) for number in range(MAX_DIRECTORIES + 5)]
    data = Workflows(UID, 7, 10).collect(places, [])
    assert data.checked == MAX_DIRECTORIES
    assert "--workflows" in data.warnings[0]


def test_only_own_regular_files_are_read(tmp_path: Path) -> None:
    path = tmp_path / "file"
    path.write_text("private\n")
    with pytest.raises(NotReadable, match="another user"):
        list(own_lines(path, UID + 1))
    with pytest.raises(NotReadable, match="larger"):
        list(own_lines(path, UID, limit=3))
    os.mkfifo(tmp_path / "pipe")
    with pytest.raises(NotReadable, match="regular"):
        list(own_lines(tmp_path / "pipe", UID))
    with pytest.raises(NotReadable, match="No such file"):
        list(own_lines(tmp_path / "missing", UID))


def test_logs_of_other_users_are_only_counted(cluster: Cluster) -> None:
    places = [cluster.home / "w7", cluster.home / "nf"]
    data = Workflows(UID + 1, 7, 10).collect(places, [])
    # In a shared project this is normal, so it is not a warning.
    assert (data.runs, data.warnings, data.not_own) == ([], [], 2)


def test_processes(tmp_path: Path) -> None:
    def process(number: int, *words: str) -> None:
        folder = tmp_path / str(number)
        folder.mkdir()
        (folder / "cmdline").write_bytes("\0".join(words).encode())
        (folder / "cwd").symlink_to(f"/work/{number}")

    process(1, "python", "/env/bin/snakemake", "-j4")
    process(2, "python", "/lib/snakemake/__main__.py")
    process(3, "java", "nextflow.cli.Launcher", "run")
    process(4, "vim", "snakemake.txt")
    (tmp_path / "5").mkdir()
    (tmp_path / "self").mkdir()
    found = running_engines(UID, tmp_path)
    assert found == {"Snakemake": {"/work/1", "/work/2"}, "Nextflow": {"/work/3"}}
    assert running_engines(UID + 1, tmp_path)["Snakemake"] == set()
    assert running_engines(UID, tmp_path / "none")["Snakemake"] == set()


def test_place_keeps_the_secret_in_the_input(tmp_path: Path) -> None:
    """The other tests would prove nothing if the recordings had no secret."""
    place(tmp_path / "history", "nextflow/history", tmp_path)
    assert SECRET in (tmp_path / "history").read_text()


def test_runs_above_the_limit_are_counted(cluster: Cluster) -> None:
    data = Workflows(UID, 7, 1).collect([cluster.home / "w9"], [])
    assert (len(data.runs), data.not_read) == (1, 2)
