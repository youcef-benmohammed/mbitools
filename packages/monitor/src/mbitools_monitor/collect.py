"""Ask every source once, and combine the answers in one snapshot."""

import os
import pwd
import time
from pathlib import Path

from mbitools_monitor.config import Config
from mbitools_monitor.discovery import Workflows
from mbitools_monitor.history import History, HistoryError
from mbitools_monitor.model import Capability, Snapshot
from mbitools_monitor.slurm import Slurm


def current_user() -> str:
    """The real user. Variables such as $USER could name somebody else."""
    try:
        return pwd.getpwuid(os.getuid()).pw_name
    except KeyError:
        return str(os.getuid())


class Collector:
    """Keeps what does not change between two collections."""

    def __init__(self, config: Config, history: History | None) -> None:
        self.config, self.history = config, history
        self.user = current_user()
        self.slurm = Slurm(self.user, os.getuid(), config.days, config.timeout)
        self.workflows = Workflows(os.getuid(), config.days, config.runs)

    def collect(self) -> Snapshot:
        now = int(time.time())
        slurm = self.slurm.collect()
        snapshot = Snapshot(
            collected_at=now,
            user=self.user,
            cluster=slurm.cluster,
            days=self.config.days,
            jobs=slurm.jobs,
            partitions=slurm.partitions,
            capabilities=slurm.capabilities,
            warnings=slurm.warnings,
            usage_note=slurm.usage_note,
        )
        directories = [*self.config.workflows, Path.cwd()]
        for path in self.config.workflows:
            if not path.is_dir():
                snapshot.warnings.append(f"Workflows: {path} is not a directory")
        if self.history is not None:
            try:
                directories += self.history.directories()
                self.history.complete(snapshot, queue_read=slurm.queue_read)
            except HistoryError as error:
                snapshot.warnings.append(f"History: {error}")
        found = self.workflows.collect(directories, snapshot.jobs)
        snapshot.workflows = found.runs
        snapshot.warnings += found.warnings
        if found.not_own:
            detail = f"{found.not_own} logs of other users were left out"
            snapshot.capabilities.append(Capability("Other users", False, detail))
        for engine in ("Snakemake", "Nextflow"):
            count = sum(run.engine == engine for run in found.runs)
            detail = f"{count} runs found in {found.checked} directories"
            if engine == "Snakemake" and found.not_read:
                detail += (
                    f". {found.not_read:,} older ones were not read: "
                    'raise "runs" in config.toml to see them'
                )
            snapshot.capabilities.append(Capability(engine, bool(count), detail))
        snapshot.jobs.sort(key=lambda job: (job.submitted or 0, job.id), reverse=True)
        return snapshot

    def save(self, snapshot: Snapshot) -> None:
        """Save the snapshot. A problem is a warning, because the result is usable."""
        if self.history is None:
            return
        try:
            self.history.save(snapshot, keep_days=self.config.keep_days)
        except HistoryError as error:
            snapshot.warnings.append(f"History: not saved: {error}")
