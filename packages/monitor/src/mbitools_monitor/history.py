"""Keep what was seen in one SQLite file, so that nothing is lost between two runs.

One short transaction replaces nothing until it succeeds, so an interrupted run leaves
the previous state. Write-ahead logging is not used: it does not work on NFS.
"""

import json
import os
import sqlite3
from collections import Counter, defaultdict
from collections.abc import Iterator
from contextlib import closing, contextmanager
from dataclasses import dataclass, fields
from pathlib import Path
from typing import Any

from mbitools_monitor.model import (
    Job,
    Snapshot,
    WorkflowRun,
    snapshot_from_dict,
    snapshot_to_dict,
)

SCHEMA_VERSION = 1
MAX_JOBS = 200_000
_APPLICATION_ID = 0x4D42494D  # "MBIM"
_GROUPS = ("pending", "running", "completed", "failed", "cancelled", "unknown")
_SCHEMA = """
CREATE TABLE snapshots (
    id INTEGER PRIMARY KEY, collected_at INTEGER NOT NULL, counts TEXT NOT NULL,
    workflows INTEGER NOT NULL, warnings INTEGER NOT NULL
);
CREATE TABLE latest (id INTEGER PRIMARY KEY CHECK (id = 1), document TEXT NOT NULL);
CREATE TABLE jobs (
    cluster TEXT NOT NULL, raw_id TEXT NOT NULL, submitted INTEGER NOT NULL,
    state TEXT NOT NULL, finished INTEGER NOT NULL, last_seen INTEGER NOT NULL,
    data TEXT NOT NULL, PRIMARY KEY (cluster, raw_id, submitted)
) WITHOUT ROWID;
CREATE INDEX jobs_by_time ON jobs (last_seen);
CREATE TABLE transitions (
    cluster TEXT NOT NULL, raw_id TEXT NOT NULL, submitted INTEGER NOT NULL,
    seen_at INTEGER NOT NULL, state TEXT NOT NULL
);
CREATE INDEX transitions_by_job ON transitions (cluster, raw_id, submitted);
CREATE TABLE runs (
    id TEXT PRIMARY KEY, engine TEXT NOT NULL, directory TEXT NOT NULL,
    started INTEGER, last_seen INTEGER NOT NULL, data TEXT NOT NULL
) WITHOUT ROWID;
"""


class HistoryError(Exception):
    """The history file cannot be used."""


@dataclass(frozen=True, slots=True)
class PastSnapshot:
    collected_at: int
    counts: dict[str, int]
    workflows: int
    warnings: int


@dataclass(frozen=True, slots=True)
class Transition:
    job: str
    name: str
    seen_at: int
    state: str


def job_counts(jobs: list[Job]) -> dict[str, int]:
    """Count jobs by group. A waiting array counts all of its tasks."""
    counts = Counter[str]()
    for job in jobs:
        counts[job.group] += job.waiting_tasks or 1
    return {group: counts[group] for group in _GROUPS}


def stage_times(run: WorkflowRun) -> dict[str, dict[str, float]]:
    """Summarise the finished steps of each stage."""
    stages: dict[str, dict[str, float]] = defaultdict(
        lambda: {"done": 0, "failed": 0, "timed": 0, "seconds": 0.0, "longest": 0.0}
    )
    for task in run.tasks:
        stage = stages[task.stage]
        stage["done"] += task.state == "completed"
        stage["failed"] += task.state == "failed"
        if task.state == "completed" and not task.cached and task.seconds is not None:
            stage["timed"] += 1
            stage["seconds"] += task.seconds
            stage["longest"] = max(stage["longest"], task.seconds)
    return dict(stages)


def _pack(job: Job) -> str:
    """Leave out what is unknown, which makes most records much smaller."""
    values = {item.name: getattr(job, item.name) for item in fields(Job)}
    kept = {k: v for k, v in values.items() if v not in (None, "", [], False)}
    return json.dumps(kept, ensure_ascii=False, separators=(",", ":"))


def _unpack(text: str) -> Job:
    names = {item.name for item in fields(Job)}
    return Job(**{k: v for k, v in json.loads(text).items() if k in names})


class History:
    """The history file of one user."""

    def __init__(self, path: Path) -> None:
        self.path = path

    @contextmanager
    def _open(self, *, create: bool = False) -> Iterator[sqlite3.Connection]:
        if not self.path.exists():
            if not create:
                raise HistoryError("nothing has been saved yet: run mbi-monitor first")
            # Job names and paths can be sensitive, so only the user can read them.
            flags = os.O_CREAT | os.O_WRONLY | os.O_CLOEXEC
            os.close(os.open(self.path, flags, 0o600))
        try:
            with closing(sqlite3.connect(self.path, timeout=20)) as db:
                db.isolation_level = None
                self._prepare(db, create=create)
                yield db
        except sqlite3.Error as error:
            raise HistoryError(f"{self.path.name}: {error}") from error
        except (ValueError, TypeError, KeyError) as error:
            raise HistoryError(f"{self.path.name} is damaged: {error}") from error

    def _prepare(self, db: sqlite3.Connection, *, create: bool) -> None:
        version = db.execute("PRAGMA user_version").fetchone()[0]
        application = db.execute("PRAGMA application_id").fetchone()[0]
        if (version, application) == (SCHEMA_VERSION, _APPLICATION_ID):
            return
        tables = db.execute("SELECT count(*) FROM sqlite_schema").fetchone()[0]
        if version or application or tables:
            raise HistoryError(
                f"{self.path.name} was made by another version or program"
            )
        if not create:
            raise HistoryError("nothing has been saved yet: run mbi-monitor first")
        db.execute("PRAGMA auto_vacuum = INCREMENTAL")
        db.execute("VACUUM")
        db.executescript(
            f"BEGIN IMMEDIATE; {_SCHEMA} PRAGMA application_id = {_APPLICATION_ID}; "
            f"PRAGMA user_version = {SCHEMA_VERSION}; COMMIT;"
        )

    def complete(self, snapshot: Snapshot, *, queue_read: bool) -> None:
        """Add recent jobs that Slurm no longer reports, from earlier snapshots."""
        if not self.path.exists():
            return
        if not snapshot.cluster:  # Its configuration could not be read this time.
            with self._open() as db:
                row = db.execute(
                    "SELECT cluster FROM jobs ORDER BY last_seen DESC LIMIT 1"
                ).fetchone()
            snapshot.cluster = row[0] if row else ""
        since = snapshot.collected_at - snapshot.days * 86400
        present = {(job.raw_id, job.submitted or 0): job for job in snapshot.jobs}
        with self._open() as db:
            rows = db.execute(
                "SELECT raw_id, submitted, data FROM jobs "
                "WHERE cluster = ? AND last_seen >= ?",
                (snapshot.cluster, since),
            )
            for raw_id, submitted, text in rows:
                old = _unpack(text)
                job = present.get((raw_id, submitted))
                if job is not None:
                    # Its log paths and rule may be known only from an earlier time.
                    job.stage = job.stage or old.stage
                    job.workflow = job.workflow or old.workflow
                    if job.group == "failed" and not job.logs:
                        job.logs = old.logs
                    continue
                if old.group in ("pending", "running"):
                    if not queue_read:
                        snapshot.jobs.append(old)
                        continue
                    if old.waiting_tasks:
                        continue  # Its tasks have their own entries now.
                    old.state, old.in_queue = "UNKNOWN", False
                    old.reason = "It left the queue, and its result is not known"
                snapshot.jobs.append(old)

    def save(self, snapshot: Snapshot, *, keep_days: int) -> None:
        """Save a snapshot, and remove what is older than ``keep_days``."""
        now = snapshot.collected_at
        with self._open(create=True) as db:
            db.execute("BEGIN IMMEDIATE")
            try:
                self._write(db, snapshot)
                self._prune(db, now - keep_days * 86400)
                db.execute("COMMIT")
            except BaseException:
                if db.in_transaction:
                    db.execute("ROLLBACK")
                raise
            # Python 3.11 runs only the first step of this with execute().
            db.executescript("PRAGMA incremental_vacuum;")

    def _write(self, db: sqlite3.Connection, snapshot: Snapshot) -> None:
        now, cluster = snapshot.collected_at, snapshot.cluster
        db.execute(
            "INSERT INTO snapshots (collected_at, counts, workflows, warnings) "
            "VALUES (?, ?, ?, ?)",
            (
                now,
                json.dumps(job_counts(snapshot.jobs)),
                len(snapshot.workflows),
                len(snapshot.warnings),
            ),
        )
        document = json.dumps(snapshot_to_dict(snapshot), ensure_ascii=False)
        db.execute("INSERT OR REPLACE INTO latest VALUES (1, ?)", (document,))
        known: dict[tuple[str, int], tuple[str, str]] = {
            (raw_id, submitted): (state, data)
            for raw_id, submitted, state, data in db.execute(
                "SELECT raw_id, submitted, state, data FROM jobs WHERE cluster = ?",
                (cluster,),
            )
        }
        changed, moved = [], []
        for job in snapshot.jobs:
            key = (job.raw_id, job.submitted or 0)
            data = _pack(job)
            old = known.get(key)
            # A finished job never changes, so its date is that of its end.
            seen = min(job.ended, now) if job.finished and job.ended else now
            if old is None or old[0] != job.state:
                moved.append((cluster, *key, seen, job.state))
            # The date of a lost job stays too, or it would never become old.
            active = job.group in ("pending", "running")
            if old is None or old[1] != data or active:
                changed.append((cluster, *key, job.state, job.finished, seen, data))
        db.executemany(
            "INSERT OR REPLACE INTO jobs VALUES (?, ?, ?, ?, ?, ?, ?)", changed
        )
        db.executemany("INSERT INTO transitions VALUES (?, ?, ?, ?, ?)", moved)
        db.executemany(
            "INSERT OR REPLACE INTO runs VALUES (?, ?, ?, ?, ?, ?)",
            [
                (
                    run.id,
                    run.engine,
                    run.directory,
                    run.started,
                    now,
                    json.dumps(_run_record(run), ensure_ascii=False),
                )
                for run in snapshot.workflows
            ],
        )

    def _prune(self, db: sqlite3.Connection, before: int) -> None:
        db.execute("DELETE FROM snapshots WHERE collected_at < ?", (before,))
        db.execute("DELETE FROM jobs WHERE last_seen < ?", (before,))
        db.execute("DELETE FROM runs WHERE last_seen < ?", (before,))
        # A second limit, for users with very many jobs.
        row = db.execute(
            "SELECT last_seen FROM jobs ORDER BY last_seen DESC LIMIT 1 OFFSET ?",
            (MAX_JOBS,),
        ).fetchone()
        if row:
            db.execute("DELETE FROM jobs WHERE last_seen <= ?", row)
        db.execute(
            "DELETE FROM transitions WHERE NOT EXISTS (SELECT 1 FROM jobs WHERE "
            "jobs.cluster = transitions.cluster AND jobs.raw_id = transitions.raw_id "
            "AND jobs.submitted = transitions.submitted)"
        )

    def latest(self) -> Snapshot:
        with self._open() as db:
            row = db.execute("SELECT document FROM latest").fetchone()
            if row is None:
                raise HistoryError("nothing has been saved yet: run mbi-monitor first")
            return snapshot_from_dict(json.loads(row[0]))

    def snapshots(self, most: int) -> list[PastSnapshot]:
        """The last snapshots, oldest first."""
        with self._open() as db:
            rows = db.execute(
                "SELECT collected_at, counts, workflows, warnings FROM snapshots "
                "ORDER BY id DESC LIMIT ?",
                (most,),
            ).fetchall()
        return [PastSnapshot(a, json.loads(b), c, d) for a, b, c, d in reversed(rows)]

    def transitions(self, most: int, job: str | None = None) -> list[Transition]:
        """The last changes of state, newest first."""
        with self._open() as db:
            rows = db.execute(
                "SELECT jobs.data, transitions.seen_at, transitions.state "
                "FROM transitions JOIN jobs USING (cluster, raw_id, submitted) "
                "WHERE :job IS NULL OR raw_id = :job "
                "OR json_extract(data, '$.id') = :job "
                "ORDER BY transitions.seen_at DESC, transitions.rowid DESC LIMIT :most",
                {"job": job, "most": most},
            ).fetchall()
        found = []
        for data, seen_at, state in rows:
            known = _unpack(data)
            found.append(Transition(known.id, known.label, seen_at, state))
        return found

    def runs(self, most: int) -> list[dict[str, Any]]:
        """Past workflow runs, newest first."""
        with self._open() as db:
            rows = db.execute(
                "SELECT data FROM runs ORDER BY started DESC LIMIT ?", (most,)
            ).fetchall()
        return [json.loads(row[0]) for row in rows]

    def directories(self) -> list[Path]:
        """Where workflows were seen before."""
        if not self.path.exists():
            return []
        with self._open() as db:
            rows = db.execute(
                "SELECT directory FROM runs GROUP BY directory "
                "ORDER BY max(last_seen) DESC LIMIT 100"
            ).fetchall()
        return [Path(row[0]) for row in rows]


def _run_record(run: WorkflowRun) -> dict[str, Any]:
    return {
        "id": run.id,
        "engine": run.engine,
        "name": run.name,
        "directory": run.directory,
        "status": run.status,
        "started": run.started,
        "ended": run.ended,
        "total": run.total,
        "done": run.done,
        "stages": stage_times(run),
    }
