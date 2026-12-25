import shutil
import time
from pathlib import Path

import pytest
from testbed import DATA, NOW, Cluster, Runner, add_workflows

from mbitools_monitor import cli


@pytest.fixture(autouse=True)
def _steady_world(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("TZ", "UTC")
    time.tzset()
    monkeypatch.setattr("time.time", lambda: NOW)


@pytest.fixture
def cluster(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Cluster:
    home = tmp_path / "home"
    made = Cluster(home, tmp_path / "bin")
    made.commands.mkdir()
    (home / "recorded").mkdir(parents=True)
    for path in (DATA / "slurm").iterdir():
        text = path.read_text().replace("/home/alice", str(home))
        (home / "recorded" / path.name).write_text(text)
    text = f"cat {home}/recorded"
    made.answer(
        "squeue",
        f'case "$*" in *" -O "*) {text}/squeue_details.txt;; *) '
        f"{text}/squeue.txt;; esac",
    )
    made.answer(
        "sacct",
        f'case "$*" in *--helpformat*) {text}/sacct_helpformat.txt;; *) '
        f"{text}/sacct.txt;; esac",
    )
    made.answer("sinfo", f"{text}/sinfo.txt")
    made.answer("scontrol", f"{text}/scontrol.txt")
    tools = [shutil.which(name) for name in ("sh", "cat", "sleep")]
    for tool in filter(None, tools):
        (made.commands / Path(tool).name).symlink_to(tool)
    add_workflows(home)
    (home / "proj").mkdir()
    (home / "proj" / "slurm-2.out").write_text("error: private contents")
    monkeypatch.setenv("PATH", str(made.commands))
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.chdir(home / "proj")
    monkeypatch.setattr("mbitools_monitor.collect.current_user", lambda: "alice")
    monkeypatch.setattr(
        "mbitools_monitor.discovery.running_engines",
        lambda uid: {"Snakemake": set(), "Nextflow": set()},
    )
    return made


@pytest.fixture
def monitor(capsys: pytest.CaptureFixture[str]) -> Runner:
    """Run the command line, and return its status, output and errors."""

    def run(*arguments: str) -> tuple[int, str, str]:
        try:
            status = cli.main(arguments)
        except SystemExit as error:
            status = int(error.code or 0)
        captured = capsys.readouterr()
        return status, captured.out, captured.err

    return run
