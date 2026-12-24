import json
import os
import subprocess
import sys
from pathlib import Path

SCRIPT = Path(__file__).parent.parent / "benchmarks" / "scan_threads.py"


def test_benchmark_procedure(tmp_path: Path) -> None:
    path = os.pathsep.join([str(Path(sys.executable).parent), os.environ["PATH"]])

    def benchmark(*arguments: str) -> subprocess.CompletedProcess[str]:
        command = [sys.executable, str(SCRIPT), *arguments]
        environment = {**os.environ, "PATH": path}
        return subprocess.run(command, capture_output=True, text=True, env=environment)

    trees = str(tmp_path / "trees")
    sizes = ["--trees", "4", "--directories", "3", "--files", "2"]
    assert benchmark("create", trees, *sizes).returncode == 0
    done = benchmark("run", trees, "--threads", "1,2", "--repeats", "2")
    assert done.returncode == 0, done.stderr
    result = json.loads(done.stdout)
    assert [len(r["seconds"]) for r in result["results"]] == [2, 2]
    assert str(tmp_path) not in done.stdout
    assert "created on this computer" in done.stderr
    reused = benchmark("run", trees, "--first-tree", "1", "--threads", "1,2")
    assert "unused trees are needed" in reused.stderr
