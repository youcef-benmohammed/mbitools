"""Test MBITools Storage on a Slurm cluster, in one job.

`submit` creates synthetic files and submits a job that runs every check. The results
hold no paths, computer names or user names. See docs/storage/validation.md.
"""

import argparse
import getpass
import json
import os
import platform
import shlex
import shutil
import signal
import subprocess
import sys
import tempfile
import time
from pathlib import Path

STORAGE = Path(sys.executable).parent / "mbi-storage"
HERE = Path(__file__).resolve().parent
BENCHMARK = HERE.parent / "benchmarks" / "scan_threads.py"
THREADS, ROUNDS = (1, 2, 4), 2
SKIPPED = ".snapshot*"  # Old versions that some file servers show in every directory.
SHOWN_OPTIONS = ("vers", "ac", "noac", "nocto", "rdirplus", "nordirplus", "nconnect")
SPARE_MINUTES = 45  # For everything except the project's own scan and `du`.


class Results:
    """Results so far, saved after every step in case the job is stopped."""

    def __init__(self, directory: Path, private: list[str]) -> None:
        self.directory = directory
        self.private = sorted({p for p in private if len(p) > 2}, key=len, reverse=True)
        self.steps: dict[str, dict] = {}
        self.environment = {
            "kernel": platform.release(),
            "python": platform.python_version(),
            "cpus": len(os.sched_getaffinity(0)),
            "date": time.strftime("%Y-%m-%d", time.gmtime()),
        }

    def hide(self, value: object) -> object:
        """Hide private names in values, but not in the names of the fields."""
        if isinstance(value, dict):
            return {name: self.hide(item) for name, item in value.items()}
        if isinstance(value, list | tuple):
            return [self.hide(item) for item in value]
        if isinstance(value, str):
            for name in self.private:
                value = value.replace(name, "HIDDEN")
        return value

    def add(self, name: str, result: str, **details: object) -> None:
        self.steps[name] = {
            "result": result,
            **{k: self.hide(v) for k, v in details.items()},
        }
        document = {"environment": self.environment, "steps": self.steps}
        text = json.dumps(document, indent=2, ensure_ascii=False)
        (self.directory / "results.json").write_text(text + "\n", encoding="utf-8")
        print(f"{result:8} {name}", flush=True)


class Done:
    """A finished command, with the time and memory that it used."""

    def __init__(
        self, command: list[object], log: Path, minutes: float | None = None
    ) -> None:
        start = time.monotonic()
        self.stopped = False
        with tempfile.TemporaryFile() as output, log.open("ab") as errors:
            process = subprocess.Popen(
                [str(part) for part in command], stdout=output, stderr=errors
            )
            pid = 0
            while not pid:
                pid, status, usage = os.wait4(process.pid, os.WNOHANG)
                late = minutes and time.monotonic() - start > minutes * 60
                if not pid and late and not self.stopped:
                    self.stopped = True
                    process.send_signal(signal.SIGTERM)
                time.sleep(0 if pid else 0.05)
            process.returncode = self.status = os.waitstatus_to_exitcode(status)
            output.seek(0)
            self.output = output.read().decode(errors="replace")
        self.used = {
            "seconds": round(time.monotonic() - start, 1),
            "memory_mb": round(usage.ru_maxrss / 1024),
        }


def script(results: Results, name: str, *command: object) -> None:
    """Run one of the other scripts and keep the JSON that it prints."""
    done = Done([sys.executable, *command], results.directory / f"{name}.log")
    try:
        document = json.loads(done.output)
    except ValueError:
        document = None
    results.add(
        name,
        "pass" if done.status == 0 and document else "FAIL",
        **done.used,
        status=done.status,
        output=document,
    )


def project(results: Results, root: Path, minutes: float) -> None:
    """Scan real data. This reads names, sizes and dates, never file contents."""
    log = results.directory / "project.log"
    snapshot = results.directory / "project.sqlite"
    options = ("--threads", 2, "--max-rate", 500, "--exclude", SKIPPED)
    scan = Done([STORAGE, "scan", root, "-o", snapshot, *options], log, minutes)
    if scan.stopped or scan.status not in (0, 3):
        progress = [line for line in log.read_text().splitlines() if "so far" in line]
        results.add(
            "project scan",
            "stopped" if scan.stopped else "FAIL",
            **scan.used,
            status=scan.status,
            entries_so_far=progress[-1].split()[1] if progress else None,
        )
        return
    summary = Done([STORAGE, "summary", snapshot, "--format", "json"], log)
    if summary.status not in (0, 3):
        results.add("project scan", "FAIL", **scan.used, status=summary.status)
        return
    content = json.loads(summary.output)
    total = content["total"]
    entries = total["files"] + total["directories"]
    results.add(
        "project scan",
        "pass",
        **scan.used,
        status=scan.status,
        filesystem=content["scan"]["filesystem_type"],
        mount_options=[
            option
            for option in content["scan"]["mount_options"] or []
            if option.split("=")[0].startswith(SHOWN_OPTIONS)
        ],
        total=total,
        entries_per_second=round(entries / max(scan.used["seconds"], 0.1)),
        snapshot_bytes=snapshot.stat().st_size,
        omissions=content["omission_counts"],
        maybe_offline=content["maybe_offline"],
    )
    same_as_du(results, root, total["allocated_bytes"], minutes)

    findings = Done([STORAGE, "findings", snapshot, "--format", "json"], log)
    good = findings.status in (0, 3)
    rules = json.loads(findings.output)["rules"] if good else []
    results.add(
        "project findings",
        "pass" if good else "FAIL",
        **findings.used,
        status=findings.status,
        counts={rule["id"]: rule["count"] for rule in rules},
    )
    report = results.directory / "project.html"
    made = Done([STORAGE, "report", snapshot, "-o", report], log)
    good = made.status in (0, 3) and report.exists()
    size = report.stat().st_size if good else None
    results.add(
        "project report",
        "pass" if good else "FAIL",
        **made.used,
        status=made.status,
        bytes=size,
    )
    command = [STORAGE, "summary", snapshot, "--anonymous", "--format", "json"]
    hidden = Done(command, log)
    paths = [str(root), *(item["path"] for item in content["largest_files"])]
    found = any(json.dumps(path)[1:-1] in hidden.output for path in paths)
    good = hidden.status in (0, 3) and not found
    results.add("anonymous output hides paths", "pass" if good else "FAIL")


def same_as_du(results: Results, root: Path, counted: int, minutes: float) -> None:
    command = ["du", "-sx", "--block-size=1", f"--exclude={SKIPPED}", root]
    done = Done(command, results.directory / "project.log", minutes)
    if done.stopped or not done.output:
        results.add("project total is the same as du", "stopped", **done.used)
        return
    used = int(done.output.split()[0])
    difference = 100 * abs(used - counted) / max(used, 1)
    # Files in use can change between the two, so a small difference is no mistake.
    results.add(
        "project total is the same as du",
        "pass" if difference <= 1 else "DIFFERS",
        **done.used,
        du_bytes=used,
        difference_percent=round(difference, 4),
    )


def job(arguments: argparse.Namespace) -> None:
    files, root = arguments.files, arguments.project
    private = [str(files), str(Path.home()), platform.node(), getpass.getuser()]
    private += [str(files.parent), str(arguments.results)]
    if root:
        private += [str(root), root.name]
    results = Results(arguments.results, private)
    os.environ["PATH"] = f"{STORAGE.parent}:{os.environ['PATH']}"
    script(results, "basic", HERE / "validate.py", "basic", files / "basic")
    threads = ",".join(map(str, THREADS))
    options = ("--threads", threads, "--repeats", ROUNDS)
    script(results, "speed", BENCHMARK, "run", files / "speed", *options)
    if root:
        project(results, root, arguments.minutes)
    review = [n for n, step in results.steps.items() if step["result"] != "pass"]
    print("FINISHED:", f"to review: {', '.join(review)}" if review else "all passed")
    sys.exit(bool(review))


def submit(arguments: argparse.Namespace) -> None:
    if not STORAGE.exists():
        sys.exit("run this script with the Python that has mbitools-storage")
    if shutil.which("sbatch") is None:
        sys.exit("sbatch was not found: run this on a Slurm cluster")
    for path in (arguments.directory, arguments.project):
        if path and not path.is_dir():
            sys.exit(f"not a directory: {path}")
    if arguments.results.exists():
        sys.exit(f"{arguments.results} exists: choose another with --results")
    target = arguments.directory.resolve()
    root = arguments.project.resolve() if arguments.project else None
    if root and (target == root or root in target.parents):
        sys.exit("the synthetic files must be outside the project")
    results = arguments.results.absolute()
    if root and (results.resolve() == root or root in results.resolve().parents):
        sys.exit("the results must be outside the project")
    results.mkdir(mode=0o700, parents=True)
    files = Path(tempfile.mkdtemp(prefix="mbi-test-", dir=target))
    trees = len(THREADS) * ROUNDS
    print("Creating 30,000 small files. This can take a few minutes.", flush=True)
    create = [sys.executable, BENCHMARK, "create", files / "speed", "--trees", trees]
    create += ["--directories", 250]
    subprocess.run([str(part) for part in create], check=True)

    minutes = arguments.minutes
    command = [sys.executable, __file__, "job", files, results, "--minutes", minutes]
    if root:
        command += ["--project", root]
    limit = SPARE_MINUTES + (2 * minutes if root else 0)
    options = ["--job-name=mbi-test", f"--time={limit}", "--mem=4G"]
    options += ["--cpus-per-task=2", f"--output={results / 'job.log'}"]
    wrapped = shlex.join(str(part) for part in command)
    sent = subprocess.run(["sbatch", *options, "--wrap", wrapped])
    if sent.returncode:
        print("The job was refused. Correct the problem, then submit it again with:")
        print(shlex.join(["sbatch", *options, "--wrap", wrapped]))
        sys.exit(1)
    print(f"Results:  {results / 'results.json'}")
    print(f"Progress: {results / 'job.log'}")
    print(f"Remove the synthetic files afterwards: rm -r {shlex.quote(str(files))}")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    commands = parser.add_subparsers(required=True)
    first = commands.add_parser("submit", help="create files and submit the job")
    first.add_argument("directory", type=Path, help="existing directory to test in")
    first.add_argument("--results", type=Path, default=Path.home() / "mbi-cluster-test")
    first.set_defaults(run=submit)
    second = commands.add_parser("job", help="used by the job")
    second.add_argument("files", type=Path)
    second.add_argument("results", type=Path)
    second.set_defaults(run=job)
    for command in (first, second):
        command.add_argument("--project", type=Path, help="real data to scan as well")
        command.add_argument(
            "--minutes", type=int, default=120, help="limit for the project's scan"
        )
    arguments = parser.parse_args()
    arguments.run(arguments)


if __name__ == "__main__":
    main()
