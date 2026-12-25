import csv
import io
import json
import os
import signal
import subprocess
import sys
import time
from pathlib import Path

import pytest
from testbed import SECRET, Cluster, Runner

from mbitools_monitor import __version__, cli
from mbitools_monitor.output import clean, to_csv


@pytest.fixture
def directory(cluster: Cluster) -> Path:
    return cluster.home / "mbi-monitor"


def test_one_command_does_everything(monitor: Runner, directory: Path) -> None:
    status, out, err = monitor()
    assert (status, err) == (0, "")
    assert "14 pending, 2 running" in out  # With the 9 tasks of an array.
    assert "Out of memory" in out
    assert str(directory / "dashboard.html") in out
    assert sorted(path.name for path in directory.iterdir()) == [
        "dashboard.html",
        "history.sqlite",
    ]
    assert directory.stat().st_mode & 0o777 == 0o700
    for path in directory.iterdir():
        assert path.stat().st_mode & 0o777 == 0o600


def test_nothing_private_is_kept(monitor: Runner, directory: Path) -> None:
    monitor()
    text = b"".join(path.read_bytes() for path in directory.iterdir())
    text += "".join(monitor(name)[1] for name in ("jobs", "workflows")).encode()
    assert SECRET.encode() not in text  # In a recorded command line.
    assert b"private contents" not in text  # In the log of a job.
    assert b"SubmitLine" not in text


def test_scan_makes_no_dashboard(monitor: Runner, directory: Path) -> None:
    assert monitor("scan")[0] == 0
    assert [path.name for path in directory.iterdir()] == ["history.sqlite"]


def test_everything_as_json(monitor: Runner, cluster: Cluster) -> None:
    content = json.loads(monitor("scan", "--format", "json")[1])
    assert content["format"] == "mbitools-monitor"
    assert content["jobs"]
    assert content["findings"]
    assert content["complete"]


def test_saved_data_needs_no_slurm(
    monitor: Runner, cluster: Cluster, directory: Path
) -> None:
    monitor("scan")
    (cluster.home / "calls").unlink()
    assert monitor("report")[0] == 0
    assert (directory / "dashboard.html").exists()
    for name in ("jobs", "workflows", "diagnose"):
        status, out, _ = monitor(name, "--saved")
        assert (status, bool(out)) == (0, True)
    assert cluster.calls == []


def test_no_history(monitor: Runner, directory: Path, tmp_path: Path) -> None:
    assert monitor("scan", "--no-history")[0] == 0
    assert not directory.exists()
    assert monitor("--no-history", "-o", str(tmp_path / "page.html"))[0] == 0
    assert (tmp_path / "page.html").exists()
    assert not directory.exists()


def test_filters(monitor: Runner, cluster: Cluster) -> None:
    def ids(*options: str) -> list[str]:
        out = monitor("jobs", "--format", "json", *options)[1]
        return [job["id"] for job in json.loads(out)]

    assert ids("--state", "running") == ["67", "59"]
    assert ids("--name", "OOM") == ["4"]
    assert ids("--partition", "short") == []
    assert "No jobs." in monitor("jobs", "--partition", "short")[1]


def test_text_is_limited_and_data_is_not(monitor: Runner, cluster: Cluster) -> None:
    out = monitor("jobs", "--top", "3")[1]
    assert len(out.splitlines()) == 5
    assert "more: use --top" in out
    rows = list(csv.DictReader(io.StringIO(monitor("jobs", "--format", "csv")[1])))
    assert len(rows) > 50
    assert rows[0]["requested_memory"].isdigit()


@pytest.mark.parametrize("name", ["jobs", "workflows", "diagnose"])
def test_formats(monitor: Runner, cluster: Cluster, name: str) -> None:
    status, out, _ = monitor(name, "--format", "json")
    assert status == 0
    assert len(json.loads(out)) > 3
    status, out, _ = monitor(name, "--format", "csv")
    assert len(list(csv.reader(io.StringIO(out)))) > 3


def test_diagnose_one_job(monitor: Runner, cluster: Cluster) -> None:
    status, out, _ = monitor("diagnose", "3")
    assert status == 0
    assert "Command not found: job 3 (notfound)" in out
    assert "Out of memory" not in out
    status, _, err = monitor("diagnose", "123456")
    assert status == 1
    assert "not among your jobs" in err


def test_history_commands(monitor: Runner, cluster: Cluster) -> None:
    status, _, err = monitor("history")
    assert status == 1
    assert "run mbi-monitor first" in err
    monitor("scan")
    assert "New state" in monitor("history")[1]
    assert "FAILED" in monitor("history", "--job", "2")[1]
    assert "not in the history" in monitor("history", "--job", "x")[1]
    runs = monitor("history", "--runs")[1]
    assert "main.nf [sick_brenner]" in runs
    out = monitor("history", "--compare", "2", "3")[1]
    assert "Average 1" in out
    assert monitor("history", "--compare", "2", "99")[0] == 1
    assert len(json.loads(monitor("history", "--runs", "--format", "json")[1])) >= 8
    assert json.loads(monitor("history", "--format", "json")[1])["snapshots"]
    pair = monitor("history", "--compare", "1", "2", "--format", "json")[1]
    assert len(json.loads(pair)) == 2
    assert json.loads(monitor("history", "--job", "2", "--format", "json")[1])


def test_incomplete_information_has_its_own_status(
    monitor: Runner, cluster: Cluster
) -> None:
    cluster.answer("sacct", "echo 'Connection refused' >&2; exit 1")
    status, out, _ = monitor()
    assert status == 3
    assert "WARNING: History (sacct): sacct failed: Connection refused" in out
    status, out, err = monitor("jobs", "--format", "json")
    assert status == 3
    assert json.loads(out)
    assert "warning: History (sacct)" in err


def test_without_a_cluster(
    monitor: Runner, cluster: Cluster, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("PATH", str(cluster.home))
    status, _, err = monitor()
    assert status == 1
    assert "login node" in err
    status, out, _ = monitor("--workflows", str(cluster.home / "w9"))
    assert status == 0
    assert "Workflows:  2 completed, 1 failed" in out


def test_configuration(monitor: Runner, directory: Path, cluster: Cluster) -> None:
    directory.mkdir()
    config = directory / "config.toml"
    config.write_text(
        'days = 3\nworkflows = ["~/wk"]\n[thresholds]\npending_hours = 0\n'
    )
    status, out, _ = monitor("diagnose")
    assert status == 0
    assert "Waiting for a long time" in out
    assert "workflow wk" in out
    assert any("--starttime=now-3days" in call for call in cluster.calls)
    monitor("scan", "--days", "2")
    assert any("--starttime=now-2days" in call for call in cluster.calls)


@pytest.mark.parametrize(
    ("text", "words"),
    [
        ("days = 0", "days must be from 1 to 366"),
        ("days = true", "days must be"),
        ("day = 1", "unknown setting day"),
        ("workflows = 'x'", "list of directories"),
        ("[thresholds]\nspeed = 1", "unknown threshold speed"),
        ("[thresholds]\ncpu_efficiency = 'x'", "positive number"),
        ("thresholds = 1", "must be a table"),
        ("days =", "config.toml"),
    ],
)
def test_wrong_configuration(
    monitor: Runner, directory: Path, text: str, words: str
) -> None:
    directory.mkdir()
    (directory / "config.toml").write_text(text)
    status, _, err = monitor("scan")
    assert status == 1
    assert words in err


@pytest.mark.parametrize(
    "arguments",
    [
        ("--watch", "5"),
        ("--days", "0"),
        ("jobs", "--state", "x"),
        ("cancel",),
        ("--user", "bob"),
    ],
)
def test_wrong_options(monitor: Runner, arguments: tuple[str, ...]) -> None:
    assert monitor(*arguments)[0] == 2


def test_help_and_version(monitor: Runner) -> None:
    status, out, _ = monitor("--help")
    assert status == 0
    for name in ("scan", "report", "jobs", "workflows", "diagnose", "history"):
        assert name in out
    assert monitor("--version")[1].strip() == f"mbi-monitor {__version__}"


def test_options_before_and_after_a_command(
    monitor: Runner, cluster: Cluster, tmp_path: Path
) -> None:
    place = str(tmp_path / "other")
    assert monitor("--directory", place, "scan")[0] == 0
    assert monitor("jobs", "--saved", "--directory", place)[0] == 0


def test_only_a_dashboard_is_replaced(
    monitor: Runner, cluster: Cluster, tmp_path: Path
) -> None:
    precious = tmp_path / "results.html"
    precious.write_text("important")
    status, _, err = monitor("-o", str(precious))
    assert status == 1
    assert "not a dashboard" in err
    assert precious.read_text() == "important"
    assert monitor("-o", str(tmp_path))[0] == 1
    page = tmp_path / "page.html"
    assert [monitor("-o", str(page))[0] for _ in range(2)] == [0, 0]
    assert not list(tmp_path.glob(".mbi-monitor-*"))


def test_watch_repeats_until_it_is_stopped(
    monitor: Runner, directory: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    waits: list[float] = []

    def sleep(seconds: float) -> None:
        waits.append(seconds)
        if len(waits) == 3:
            raise KeyboardInterrupt

    monkeypatch.setattr("time.sleep", sleep)
    status, out, err = monitor("--watch", "30")
    assert (status, waits) == (130, [30, 30, 30])
    assert out.count("Dashboard:") == 3
    assert "interrupted" in err
    page = (directory / "dashboard.html").read_text()
    assert '<meta http-equiv="refresh" content="30">' in page


def test_watch_survives_a_restart_of_slurm(
    monitor: Runner, cluster: Cluster, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(tmp_path)
    names = ("squeue", "sacct", "sinfo", "scontrol")
    before = {name: (cluster.commands / name).read_text() for name in names}
    waits: list[float] = []

    def sleep(seconds: float) -> None:
        waits.append(seconds)
        for name in names:
            if len(waits) == 1:
                cluster.answer(name, "exit 1")
            else:
                (cluster.commands / name).write_text(before[name])
        if len(waits) == 3:
            raise KeyboardInterrupt

    monkeypatch.setattr("time.sleep", sleep)
    status, out, err = monitor("--watch", "30", "--no-history")
    assert (status, len(waits)) == (130, 3)
    assert out.count("Dashboard:") == 2
    assert err.count("Next try in 30 s") == 1


def test_names_cannot_control_the_terminal_or_a_spreadsheet() -> None:
    assert clean("a\x1b[31mb\nc") == "a\\x1b[31mb\\nc"
    assert to_csv(["x"], [{"x": "=1+1"}, {"x": -1}]) == "x\n'=1+1\n-1"


def start(cluster: Cluster, *arguments: str) -> subprocess.Popen[str]:
    source = Path(cli.__file__).parents[1]
    environment = {**os.environ, "PYTHONPATH": str(source)}
    return subprocess.Popen(
        [sys.executable, "-m", "mbitools_monitor", *arguments],
        env=environment,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )


def test_a_batch_system_can_stop_it(cluster: Cluster) -> None:
    cluster.answer("squeue", "exec sleep 30")
    process = start(cluster, "scan")
    for _ in range(200):
        if any("squeue" in call for call in cluster.calls):
            break
        time.sleep(0.05)
    process.send_signal(signal.SIGTERM)
    _, err = process.communicate(timeout=20)
    assert process.returncode == 143
    assert err == "mbi-monitor: terminated\n"


def test_a_closed_pipe_is_quiet(cluster: Cluster) -> None:
    process = start(cluster, "jobs", "--workflows", str(cluster.home / "w9"))
    assert process.stdout
    process.stdout.close()
    assert process.stderr
    assert process.stderr.read() == ""
    assert process.wait(timeout=20) in (0, 1)
    process.stderr.close()
