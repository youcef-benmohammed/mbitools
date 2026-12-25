"""The dashboard as a file, and in a real browser if there is one."""

import base64
import hashlib
import json
import os
import re
import shutil
import subprocess
from pathlib import Path
from typing import Any

import pytest
from testbed import NOW, Cluster, Runner

from mbitools_monitor.analysis import analyse
from mbitools_monitor.model import Job, Snapshot, Task, WorkflowRun
from mbitools_monitor.report import MAX_TASKS, document, to_html, workflow_record

EVIL = "</script><script>alert(1)</script><!--@@JS@@&\u2028\udce9"


START, END = '<script type="application/json" id="data">', "</script>"


def split(page: str) -> tuple[str, str]:
    """The page without its data, and the data."""
    before, start, rest = page.partition(START)
    data, end, after = rest.partition(END)
    assert start
    assert end
    return before + after, data


def data_of(page: str) -> Any:
    return json.loads(split(page)[1])


def test_the_page_is_complete(monitor: Runner, cluster: Cluster) -> None:
    monitor()
    page = (cluster.home / "mbi-monitor" / "dashboard.html").read_text()
    data = data_of(page)
    assert data["collected"] == NOW
    assert data["counts"]["running"] == 2
    assert data["findings"]
    assert data["snapshots"]
    assert data["transitions"]
    assert {run["engine"] for run in data["workflows"]} >= {"Snakemake", "Nextflow"}
    assert all(item["available"] for item in data["capabilities"])


def test_the_page_needs_no_network(monitor: Runner, cluster: Cluster) -> None:
    monitor()
    page = (cluster.home / "mbi-monitor" / "dashboard.html").read_text()
    frame = split(page)[0]
    assert "default-src 'none'" in frame
    assert not re.search(r"\b(src|href)=", frame)
    assert re.findall(r"https?://[^\"']+", frame) == ["http://www.w3.org/2000/svg"]
    assert not re.search(r"\b(fetch|XMLHttpRequest|eval|innerHTML|import)\b", frame)
    script = frame.partition("<script>")[2].partition(END)[0]
    digest = base64.b64encode(hashlib.sha256(script.encode()).digest()).decode()
    assert f"script-src 'sha256-{digest}'" in frame


def test_names_stay_data() -> None:
    job = Job("1", "1", EVIL, state="FAILED", submitted=NOW, work_dir=EVIL)
    run = WorkflowRun("r", "Snakemake", EVIL, "/p", tasks=[Task("1", EVIL)])
    snapshot = Snapshot(NOW, "alice", jobs=[job], workflows=[run], warnings=[EVIL])
    page = to_html(document(snapshot, analyse(snapshot)))
    assert page.count("</script>") == 2
    assert page.count("<!--") == 0
    assert data_of(page)["jobs"][0]["name"] == EVIL.replace("\udce9", "?")


def test_an_empty_account() -> None:
    data = data_of(to_html(document(Snapshot(NOW, "alice"), [])))
    assert data["jobs"] == []
    assert data["usage"]["cpu"] is None
    assert sum(data["counts"].values()) == 0


def test_large_accounts_are_limited_but_counted() -> None:
    jobs = [Job(str(n), str(n), state="COMPLETED") for n in range(100)]
    data = document(Snapshot(NOW, "alice", jobs=jobs), [], most=30)
    assert (len(data["jobs"]), data["jobs_left_out"]) == (30, 70)
    assert data["counts"]["completed"] == 100


def test_failed_steps_are_shown_first() -> None:
    tasks = [Task(str(n), "a", "completed") for n in range(MAX_TASKS * 2)]
    tasks.append(Task("x", "a", "failed"))
    run = WorkflowRun("r", "Snakemake", "p", "/p", tasks=tasks, expected={"a": 2000})
    record = workflow_record(run)
    assert record["tasks"][0]["id"] == "x"
    assert (len(record["tasks"]), record["tasks_total"]) == (MAX_TASKS, len(tasks))
    stage = record["stages"][0]
    assert (stage["done"], stage["failed"]) == (MAX_TASKS * 2, 1)
    assert stage["pending"] == 2000 - len(tasks)


def test_a_missing_value_is_never_a_zero() -> None:
    job = Job("1", "1", state="COMPLETED", elapsed=100, started=NOW, submitted=NOW)
    data = document(Snapshot(NOW, "alice", jobs=[job]), [])
    (record,) = data["jobs"]
    for name in ("cpu", "memory", "time", "max_rss", "gpu_utilization"):
        assert record[name] is None
    for name in ("cpu", "memory", "time"):
        assert record[f"{name}_missing"]
    (group,) = data["groups"]
    assert (group["cpu"], group["memory_peak"]) == (None, None)
    assert group["cpu_missing"]


def render(page: Path) -> str:
    """Run the page in Chrome or Chromium, and return the document it builds."""
    names = ("google-chrome", "chromium", "chromium-browser")
    found = [shutil.which(name, path="/usr/bin:/usr/local/bin") for name in names]
    found.append(shutil.which("/opt/pw-browsers/chromium"))
    browser = next(filter(None, found), None)
    if browser is None:
        pytest.skip("needs Chrome or Chromium")
    options = ["--headless", "--no-sandbox", "--disable-gpu", "--dump-dom"]
    done = subprocess.run(
        [
            browser,
            *options,
            f"--user-data-dir={page.parent / 'profile'}",
            page.as_uri(),
        ],
        # The simulated cluster hides the system's programs, but Chrome needs them.
        env={**os.environ, "PATH": "/usr/local/bin:/usr/bin:/bin"},
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert done.returncode == 0, done.stderr
    return done.stdout.partition(START)[0]


def test_a_browser_shows_every_section(
    monitor: Runner, cluster: Cluster, tmp_path: Path
) -> None:
    page = tmp_path / "page.html"
    monitor("-o", str(page))
    shown = render(page)
    titles = (
        "Important alerts",
        "Requested and used",
        "Workflow runs",
        "Failed jobs by reason",
        "Slowest workflow stages",
        "Information sources",
    )
    for title in titles:
        assert f"<h2>{title}</h2>" in shown
    assert "notfound" in shown
    assert not re.search(r">[^<]*\b(undefined|NaN|null|\[object)\b", shown)


def test_a_browser_does_not_run_names(tmp_path: Path) -> None:
    evil = "<img src=x onerror=\"document.title='broken'\">"
    job = Job("1", "1", evil, state="FAILED", submitted=NOW)
    run = WorkflowRun("r", "Nextflow", evil, "/p", tasks=[Task("1", evil)])
    snapshot = Snapshot(NOW, evil, jobs=[job], workflows=[run], warnings=[evil])
    page = tmp_path / "page.html"
    page.write_text(to_html(document(snapshot, analyse(snapshot))))
    shown = render(page)
    assert "<img" not in shown
    assert shown.count("&lt;img") > 5
    assert "<title>MBITools Monitor</title>" in shown


def test_a_browser_shows_an_empty_account(tmp_path: Path) -> None:
    page = tmp_path / "page.html"
    page.write_text(to_html(document(Snapshot(NOW, "alice"), [])))
    assert "You have no jobs in this period." in render(page)
