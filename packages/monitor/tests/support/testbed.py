"""A small cluster, rebuilt from the output of real tools.

The files in ``data`` were recorded on a test cluster with Slurm 23.11.4, Snakemake
7.32.4, 8.30.0 and 9.27.2, and Nextflow 25.10.2. ``alice`` and all paths are invented.
"""

import os
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

DATA = Path(__file__).parents[1] / "data"
NOW = 1798207760  # Just after the recording.
SECRET = "SECRETTOKEN"  # noqa: S105  # It is in the recorded command lines.


Runner = Callable[..., tuple[int, str, str]]


@dataclass
class Cluster:
    """Fake Slurm commands that print recorded output, and a home with workflows."""

    home: Path
    commands: Path

    def answer(self, name: str, script: str) -> None:
        """Replace a command with a shell script."""
        path = self.commands / name
        path.write_text(f"#!/bin/sh\necho $0 $* >> {self.home}/calls\n{script}\n")
        path.chmod(0o755)

    def remove(self, *names: str) -> None:
        for name in names:
            (self.commands / name).unlink()

    def output(self, name: str) -> Path:
        return self.home / "recorded" / f"{name}.txt"

    @property
    def calls(self) -> list[str]:
        path = self.home / "calls"
        return path.read_text().splitlines() if path.exists() else []


def recorded(name: str) -> str:
    return (DATA / name).read_text()


def add_workflows(home: Path) -> None:
    logs = {
        "w7": {"2026-12-25T135400.000000": "7.32.4-failed"},
        "w8": {
            "2026-12-25T135530.264666": "8.30.0-failed",
            "2026-12-25T135721.661508": "8.30.0-completed",
        },
        "w9": {
            "2026-12-25T135533.430790": "9.27.2-failed",
            "2026-12-25T135738.101050": "9.27.2-completed",
            "2026-12-25T135941.575057": "9.27.2-nothing",
        },
        "wk": {"2026-12-25T135533.599101": "9.27.2-killed"},
    }
    for directory, runs in logs.items():
        for time_, name in runs.items():
            target = home / directory / ".snakemake" / "log" / f"{time_}.snakemake.log"
            place(target, f"snakemake/{name}.log", home)
        (home / directory / "logs").mkdir()
        (home / directory / "logs" / "align_s2.log").write_text("bad reference")
    place(home / "nf" / ".nextflow" / "history", "nextflow/history", home)
    place(home / "nf" / ".nextflow.log", "nextflow/current.log", home)
    place(home / "nf" / ".nextflow.log.1", "nextflow/previous.log", home)


def place(target: Path, name: str, home: Path, *, age: int = 1800) -> None:
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(recorded(name).replace("/home/alice", str(home)))
    os.utime(target, (NOW - age, NOW - age))
