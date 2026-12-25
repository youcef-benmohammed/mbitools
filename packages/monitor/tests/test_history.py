import os
import sqlite3
import time
from contextlib import closing
from pathlib import Path

import pytest
from testbed import NOW

from mbitools_monitor import history as module
from mbitools_monitor.history import History, HistoryError, job_counts
from mbitools_monitor.model import Job, Snapshot, Task, WorkflowRun

DAY = 86400


def snapshot(
    *jobs: Job, at: int = NOW, runs: list[WorkflowRun] | None = None
) -> Snapshot:
    return Snapshot(at, "alice", "c1", jobs=list(jobs), workflows=runs or [])


def job(number: str, state: str, **values: object) -> Job:
    made = Job(number, number, "align", state=state, submitted=NOW - 500)
    for name, value in values.items():
        setattr(made, name, value)
    return made


@pytest.fixture
def history(tmp_path: Path) -> History:
    return History(tmp_path / "history.sqlite")


def test_a_snapshot_comes_back_unchanged(history: History) -> None:
    run = WorkflowRun("id", "Snakemake", "p", "/p", tasks=[Task("1", "a", logs=["x"])])
    saved = snapshot(job("1", "RUNNING", logs=["/log"]), runs=[run])
    history.save(saved, keep_days=90)
    assert history.latest() == saved
    assert history.directories() == [Path("/p")]
    assert history.path.stat().st_mode & 0o777 == 0o600


def test_changes_of_state(history: History) -> None:
    for step, state in enumerate(["PENDING", "RUNNING", "RUNNING", "FAILED"]):
        saved = job("1", state, ended=NOW + 170 if state == "FAILED" else None)
        history.save(snapshot(saved, at=NOW + 60 * step), keep_days=90)
    changes = history.transitions(10, "1")
    assert [(c.state, c.seen_at - NOW) for c in changes] == [
        ("FAILED", 170),
        ("RUNNING", 60),
        ("PENDING", 0),
    ]
    assert history.transitions(10, "2") == []
    assert len(history.snapshots(10)) == 4
    assert [s.collected_at - NOW for s in history.snapshots(2)] == [120, 180]


def test_a_used_number_does_not_mix_two_jobs(history: History) -> None:
    history.save(snapshot(job("1", "FAILED", submitted=NOW - 9000)), keep_days=90)
    now = snapshot(job("1", "RUNNING"))
    history.complete(now, queue_read=True)
    assert sorted(j.state for j in now.jobs) == ["FAILED", "RUNNING"]


def test_a_job_that_vanished_has_an_unknown_result(history: History) -> None:
    history.save(snapshot(job("1", "RUNNING"), job("2", "COMPLETED")), keep_days=90)
    now = snapshot(at=NOW + 60)
    history.complete(now, queue_read=True)
    states = {j.id: (j.state, j.reason) for j in now.jobs}
    assert states["1"][0] == "UNKNOWN"
    assert "not known" in states["1"][1]
    assert states["2"][0] == "COMPLETED"


def test_a_lost_job_becomes_old_too(history: History) -> None:
    history.save(snapshot(job("1", "RUNNING")), keep_days=10)
    for day in range(1, 13):
        now = snapshot(at=NOW + day * DAY)
        history.complete(now, queue_read=True)
        assert [j.state for j in now.jobs] == (["UNKNOWN"] if day <= 8 else [])
        history.save(now, keep_days=10)
    assert history.transitions(10, "1") == []


def test_nothing_is_concluded_if_the_queue_cannot_be_read(history: History) -> None:
    history.save(snapshot(job("1", "RUNNING")), keep_days=90)
    now = snapshot(at=NOW + 60)
    now.cluster = ""  # The configuration cannot be read either.
    history.complete(now, queue_read=False)
    assert [j.state for j in now.jobs] == ["RUNNING"]
    assert now.cluster == "c1"


def test_an_array_that_started_does_not_vanish(history: History) -> None:
    waiting = job("7", "PENDING", waiting_tasks=9)
    history.save(snapshot(waiting), keep_days=90)
    now = snapshot(at=NOW + 60)
    history.complete(now, queue_read=True)
    assert now.jobs == []
    assert job_counts([waiting])["pending"] == 9


def test_earlier_knowledge_is_kept(history: History) -> None:
    old = job("1", "FAILED", stage="sort", workflow="w", logs=["/l"])
    history.save(snapshot(old), keep_days=90)
    now = snapshot(job("1", "FAILED"), at=NOW + 60)
    history.complete(now, queue_read=True)
    assert (now.jobs[0].stage, now.jobs[0].logs) == ("sort", ["/l"])


def test_old_records_are_removed(history: History) -> None:
    old = snapshot(
        job("1", "COMPLETED", ended=NOW), runs=[WorkflowRun("r", "S", "p", "/p")]
    )
    history.save(old, keep_days=10)
    history.save(snapshot(job("2", "COMPLETED"), at=NOW + 11 * DAY), keep_days=10)
    with closing(sqlite3.connect(history.path)) as db:
        for table in ("snapshots", "jobs", "transitions"):
            assert db.execute(f"SELECT count(*) FROM {table}").fetchone()[0] == 1  # noqa: S608
        assert db.execute("SELECT count(*) FROM runs").fetchone()[0] == 0


def test_the_number_of_jobs_is_limited(
    history: History, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(module, "MAX_JOBS", 5)
    jobs = [job(str(n), "COMPLETED", ended=NOW - 100 + n) for n in range(20)]
    history.save(snapshot(*jobs), keep_days=90)
    with closing(sqlite3.connect(history.path)) as db:
        ids = {row[0] for row in db.execute("SELECT raw_id FROM jobs")}
    assert ids == {"15", "16", "17", "18", "19"}


def test_an_interrupted_save_changes_nothing(
    history: History, monkeypatch: pytest.MonkeyPatch
) -> None:
    history.save(snapshot(job("1", "RUNNING")), keep_days=90)

    def stop(*_: object) -> None:
        raise KeyboardInterrupt

    monkeypatch.setattr(History, "_prune", stop)
    with pytest.raises(KeyboardInterrupt):
        history.save(snapshot(job("1", "FAILED"), at=NOW + 60), keep_days=90)
    assert history.latest().jobs[0].state == "RUNNING"
    assert len(history.snapshots(10)) == 1


def test_before_the_first_save(history: History) -> None:
    history.complete(snapshot(), queue_read=True)
    assert history.directories() == []
    with pytest.raises(HistoryError, match="run mbi-monitor first"):
        history.latest()
    assert not history.path.exists()
    history.path.touch()  # A first save that was killed at once.
    with pytest.raises(HistoryError, match="run mbi-monitor first"):
        history.latest()
    history.save(snapshot(), keep_days=1)
    assert history.latest().jobs == []


def test_files_that_are_not_a_history(history: History) -> None:
    history.path.write_text("notes of the user, which must stay" * 100)
    with pytest.raises(HistoryError):
        history.save(snapshot(), keep_days=1)
    assert history.path.read_text().startswith("notes of the user")
    history.path.unlink()
    with closing(sqlite3.connect(history.path)) as db:
        db.execute("CREATE TABLE mine (x)")
        db.commit()
    with pytest.raises(HistoryError, match="another version or program"):
        history.save(snapshot(), keep_days=1)


def test_a_damaged_record_is_reported(history: History) -> None:
    history.save(snapshot(job("1", "RUNNING")), keep_days=90)
    with closing(sqlite3.connect(history.path)) as db:
        db.execute("UPDATE latest SET document = '{\"jobs\": 3'")
        db.commit()
    with pytest.raises(HistoryError, match="damaged"):
        history.latest()


def test_a_large_history_stays_fast(history: History) -> None:
    jobs = [
        job(str(n), "COMPLETED", ended=NOW - 1, submitted=NOW - n)
        for n in range(20_000)
    ]
    start = time.perf_counter()
    history.save(snapshot(*jobs), keep_days=90)
    size = history.path.stat().st_size
    for step in range(3):
        now = snapshot(*jobs[:100], at=NOW + step)
        history.complete(now, queue_read=True)
        assert len(now.jobs) == 20_000
        history.save(now, keep_days=90)
    assert time.perf_counter() - start < 40
    assert history.path.stat().st_size < size * 1.2


def test_a_directory_without_write_permission(tmp_path: Path) -> None:
    if os.getuid() == 0:
        pytest.skip("root can write everywhere")
    tmp_path.chmod(0o500)
    with pytest.raises(OSError, match="denied"):
        History(tmp_path / "h.sqlite").save(snapshot(), keep_days=1)
