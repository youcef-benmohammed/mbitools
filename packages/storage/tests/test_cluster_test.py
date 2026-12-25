import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

SCRIPT = Path(__file__).parent.parent / "validation" / "cluster_test.py"


@pytest.fixture
def places(tmp_path: Path) -> Path:
    """A home, a scratch and a project directory, and an sbatch that runs at once."""
    for name in ("home", "scratch", "bin", "hidden_project/many"):
        (tmp_path / name).mkdir(parents=True)
    sbatch = tmp_path / "bin" / "sbatch"
    sbatch.write_text(
        '#!/bin/sh\nfor last; do :; done\nsh -c "$last" > "$HOME/job" 2>&1 || true\n'
    )
    sbatch.chmod(0o755)
    for name in ("a", "b"):
        (tmp_path / "hidden_project" / f"{name}.sam").write_bytes(b"x" * 2_000_000)
    return tmp_path


def submit(places: Path, *arguments: object) -> subprocess.CompletedProcess[str]:
    command = [sys.executable, SCRIPT, "submit", *arguments]
    path = f"{places / 'bin'}:{os.environ['PATH']}"
    environment = {**os.environ, "HOME": str(places / "home"), "PATH": path}
    return subprocess.run(
        [str(part) for part in command], capture_output=True, text=True, env=environment
    )


def test_every_step_passes_and_results_hide_names(places: Path) -> None:
    project = places / "hidden_project"
    done = submit(places, places / "scratch", "--project", project)
    assert done.returncode == 0, done.stderr
    log = (places / "home" / "job").read_text()
    assert "FINISHED: all passed" in log, log
    text = (places / "home" / "mbi-cluster-test" / "results.json").read_text()
    steps = json.loads(text)["steps"]
    assert len(steps) == 7
    assert steps["project scan"]["total"]["files"] == 2
    assert steps["project total is the same as du"]["difference_percent"] == 0
    assert steps["project findings"]["counts"]["uncompressed-sequencing"] == 2
    assert str(places) not in text
    assert "hidden_project" not in text
    again = submit(places, places / "scratch")
    assert "exists: choose another" in again.stderr


def test_a_failed_step_is_reported_without_paths(places: Path) -> None:
    results = places / "home" / "results"
    results.mkdir()
    (places / "scratch" / "basic").mkdir()  # validate.py wants to create it.
    command = [sys.executable, SCRIPT, "job", places / "scratch", results]
    done = subprocess.run(
        [str(part) for part in command], capture_output=True, text=True
    )
    assert done.returncode == 1
    assert "FINISHED: to review: basic, speed" in done.stdout
    assert str(places) not in (results / "results.json").read_text()


def test_nothing_is_created_inside_the_project(places: Path) -> None:
    project = places / "hidden_project"
    before = sorted(project.rglob("*"))
    inside = submit(places, project, "--project", project)
    assert "must be outside the project" in inside.stderr
    results = submit(
        places, places / "scratch", "--project", project, "--results", project / "r"
    )
    assert "must be outside the project" in results.stderr
    assert sorted(project.rglob("*")) == before


def test_a_project_named_like_a_field_keeps_the_results_intact(places: Path) -> None:
    project = places / "files"
    (places / "hidden_project").rename(project)
    assert submit(places, places / "scratch", "--project", project).returncode == 0
    text = (places / "home" / "mbi-cluster-test" / "results.json").read_text()
    assert json.loads(text)["steps"]["project scan"]["total"]["files"] == 2
    assert str(places) not in text
