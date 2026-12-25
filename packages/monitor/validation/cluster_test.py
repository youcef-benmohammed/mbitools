"""Check Monitor on a real Slurm cluster, with a few very small jobs.

Monitor itself never submits anything. This script does, to know the right answers:
it submits seven jobs of one CPU that end within minutes, waits for them, and compares
what Monitor reports. It cancels only the last of its own jobs, which cannot start.

    python cluster_test.py [--partition NAME] [--account NAME]

results.json holds states, versions and times, and no user, job, path or node names.
"""

import argparse
import json
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

SHORT = ["--ntasks=1", "--cpus-per-task=1", "--time=2", "--mem=100M"]
OOM = "x=bytearray(400*1024**2); import time; time.sleep(5)"
# Name, options, script, and the finding that is expected.
JOBS: list[tuple[str, list[str], str, str]] = [
    ("good", [], "sleep 5", ""),
    ("fail", [], "exit 3", "failed"),
    ("notfound", [], "command-that-does-not-exist", "exit-127"),
    ("oom", [], f"{sys.executable} -c '{OOM}'", "out-of-memory"),
    ("timeout", ["--time=1"], "sleep 600", "time-limit"),
    ("array", ["--array=1-2"], "sleep 5", ""),
]
STATES = {
    "good": {"COMPLETED"},
    "fail": {"FAILED"},
    "notfound": {"FAILED"},
    "oom": {"OUT_OF_MEMORY", "FAILED"},
    "timeout": {"TIMEOUT"},
    "array": {"COMPLETED"},
}


def submit(name: str, options: list[str], script: str, folder: Path) -> str:
    command = ["sbatch", "--parsable", f"--job-name=mbi-test-{name}"]
    command += [f"--chdir={folder}", *SHORT, *options, f"--wrap={script}"]
    done = subprocess.run(command, capture_output=True, text=True)
    if done.returncode != 0:
        raise SystemExit(f"sbatch refused {name}: {done.stderr.strip()}")
    return done.stdout.strip().partition(";")[0]


def look(monitor: str, folder: Path) -> tuple[dict[str, Any], float, int]:
    command = [monitor, "scan", "--format", "json", "--directory", str(folder / "data")]
    start = time.monotonic()
    done = subprocess.run(command, capture_output=True, text=True)
    seconds = round(time.monotonic() - start, 1)
    if done.returncode not in (0, 3):
        raise SystemExit(f"mbi-monitor failed: {done.stderr.strip()}")
    return json.loads(done.stdout), seconds, done.returncode


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--partition")
    parser.add_argument("--account")
    parser.add_argument("--wait", type=int, default=30, help="minutes (default: 30)")
    arguments = parser.parse_args()
    beside = Path(sys.executable).with_name("mbi-monitor")
    monitor = str(beside) if beside.exists() else shutil.which("mbi-monitor")
    if monitor is None:
        raise SystemExit("mbi-monitor is not installed in this environment")
    folder = Path.home() / "mbi-monitor-test"
    folder.mkdir(exist_ok=True)
    extra = [
        f"--{name}={value}"
        for name in ("partition", "account")
        if (value := getattr(arguments, name))
    ]
    numbers = {
        name: submit(name, [*extra, *options], script, folder)
        for name, options, script, _ in JOBS
    }
    blocked = submit(
        "blocked", [*extra, f"--dependency=afterok:{numbers['fail']}"], "true", folder
    )
    try:
        print(f"Submitted 7 small jobs. Waiting for up to {arguments.wait} minutes.")
        checks: dict[str, str] = {}
        waiting = running = False
        limit = time.monotonic() + arguments.wait * 60
        while True:
            content, seconds, status = look(monitor, folder)
            jobs = {
                name: [j for j in content["jobs"] if j["id"].split("_")[0] == number]
                for name, number in numbers.items()
            }
            states = [j["group"] for found in jobs.values() for j in found]
            waiting |= "pending" in states
            running |= "running" in states
            open_jobs = sum(state in ("pending", "running") for state in states)
            if all(jobs.values()) and not open_jobs:
                break
            if time.monotonic() > limit:
                checks["all jobs ended in time"] = f"FAIL: {open_jobs} are left"
                break
            print(f"  {open_jobs} jobs are left", flush=True)
            time.sleep(30)
        content, seconds, status = look(monitor, folder)
        found: dict[str, list[str]] = {}
        for finding in content["findings"]:
            found.setdefault(finding["rule"], []).extend(finding["jobs"])
        for name, _, _, rule in JOBS:
            shown = sorted({j["state"] for j in jobs[name]})
            good = bool(shown) and set(shown) <= STATES[name]
            checks[f"{name}: state"] = "pass" if good else f"FAIL: {shown}"
            if rule:
                causes = sorted({j["cause"] for j in jobs[name]})
                listed = numbers[name] in found.get(rule, [])
                good = causes == [rule] and listed
                checks[f"{name}: explained"] = "pass" if good else f"FAIL: {causes}"
                logs = all(j["logs"] for j in jobs[name])
                checks[f"{name}: log found"] = "pass" if logs else "FAIL"
        checks["array: two tasks"] = "pass" if len(jobs["array"]) == 2 else "FAIL"
        good_job = jobs["good"][0] if jobs["good"] else {}
        for name in ("cpu", "memory"):
            missing = good_job.get(f"{name}_missing")
            checks[f"good: {name} measured"] = f"no: {missing}" if missing else "pass"
        stuck = [j for j in content["jobs"] if j["id"] == blocked]
        reason = stuck[0]["reason"] if stuck else "not listed"
        checks["blocked: reason"] = (
            "pass" if blocked in found.get("cannot-start", []) else f"no: {reason}"
        )
    finally:
        # Also after Ctrl+C: this job could never start, and would stay in the queue.
        subprocess.run(["scancel", blocked], capture_output=True)
    page = subprocess.run(
        [monitor, "report", "--directory", str(folder / "data")], capture_output=True
    )
    checks["dashboard"] = "pass" if page.returncode == 0 else "FAIL"
    version = subprocess.run(["sinfo", "--version"], capture_output=True, text=True)
    match = re.search(r"\d+\.\d+\.\d+", version.stdout)
    results = {
        "monitor": content["version"],
        "slurm": match[0] if match else "unknown",
        "python": sys.version.split()[0],
        "exit_status": status,
        "seconds": seconds,
        "jobs": len(content["jobs"]),
        "warnings": len(content["warnings"]),
        "sources": {c["name"]: c["available"] for c in content["capabilities"]},
        "seen_waiting": waiting,
        "seen_running": running,
        "checks": checks,
    }
    (folder / "results.json").write_text(json.dumps(results, indent=2) + "\n")
    print(json.dumps(results, indent=2))
    print(
        f"Saved in {folder / 'results.json'}. Dashboard: {folder}/data/dashboard.html"
    )
    return any(value.startswith("FAIL") for value in checks.values())


if __name__ == "__main__":
    raise SystemExit(main())
