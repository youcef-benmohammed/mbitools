"""Monitor changes nothing except its own files, and talks to nobody but Slurm."""

import ast
import os
import re
import stat
import subprocess
import sys
from pathlib import Path

from testbed import Cluster

import mbitools_monitor

SOURCE = Path(mbitools_monitor.__file__).parent
_WATCHER = """
import sys, pwd, os, types
events = []
WRITE = os.O_WRONLY | os.O_RDWR | os.O_CREAT | os.O_TRUNC | os.O_APPEND
def hook(name, details):
    if name == "open":
        path, mode, flags = details
        if flags & WRITE and not isinstance(path, int):
            events.append(f"write {os.fsdecode(path)}")
    elif name in ("os.remove", "os.rename", "os.mkdir", "os.rmdir", "os.chmod",
                  "os.link", "os.symlink", "os.truncate", "os.utime", "os.chown",
                  "sqlite3.connect"):
        events.append(f"{name} {os.fsdecode(details[0])}")
    elif name.startswith(("socket.", "os.system", "os.exec", "os.kill", "os.fork")):
        events.append(name)
    elif name == "subprocess.Popen":
        events.append("run " + " ".join(details[1]))
real = pwd.getpwuid(os.getuid())
pwd.getpwuid = lambda uid: types.SimpleNamespace(pw_name="alice")
from mbitools_monitor.cli import main
sys.addaudithook(hook)
main(sys.argv[2:])
found = list(events)
open(sys.argv[1], "w").write("\\n".join(found))
"""


def listing(root: Path) -> dict[str, tuple[int, int, int]]:
    found = {}
    for path in root.rglob("*"):
        info = path.lstat()
        if stat.S_ISREG(info.st_mode) and path.name != "calls":
            found[str(path)] = (info.st_size, info.st_mtime_ns, info.st_mode)
    return found


def test_only_own_files_are_written(cluster: Cluster, tmp_path: Path) -> None:
    before = listing(cluster.home)
    record = tmp_path / "events"
    done = subprocess.run(
        [
            sys.executable,
            "-c",
            _WATCHER,
            str(record),
            "--workflows",
            str(cluster.home / "w9"),
        ],
        env={**os.environ, "PYTHONPATH": str(SOURCE.parent)},
        capture_output=True,
        text=True,
    )
    assert done.returncode == 0, done.stderr
    events = record.read_text().splitlines()
    own = str(cluster.home / "mbi-monitor")
    commands = [event for event in events if event.startswith("run ")]
    # The commands read from /dev/null, so that they never wait for a person.
    others = [e for e in events if e not in commands and e != "write /dev/null"]
    assert others
    for event in others:
        assert event.split(" ", 1)[1].startswith(own) or "__pycache__" in event, event
    allowed = re.compile(r"run (squeue|sacct|sinfo|scontrol show config)\b")
    assert commands
    assert all(allowed.match(event) for event in commands), commands
    after = listing(cluster.home)
    assert {path: after[path] for path in before} == before
    assert {Path(path).name for path in set(after) - set(before)} == {
        "dashboard.html",
        "history.sqlite",
    }


def test_the_source_has_one_place_that_starts_programs() -> None:
    forbidden = {"socket", "urllib", "http", "requests", "ctypes", "smtplib", "ftplib"}
    for path in SOURCE.glob("*.py"):
        for node in ast.walk(ast.parse(path.read_text())):
            names = []
            if isinstance(node, ast.Import):
                names = [alias.name for alias in node.names]
            elif isinstance(node, ast.ImportFrom):
                names = [node.module or ""]
            for name in names:
                assert name.partition(".")[0] not in forbidden, path
                assert name != "subprocess" or path.name == "commands.py"


def test_no_command_can_change_a_job() -> None:
    text = "".join(path.read_text() for path in SOURCE.glob("*.py"))
    for word in ("scancel", "sbatch", "srun", "scontrol update", 'requeue"', "sudo"):
        assert word not in text
