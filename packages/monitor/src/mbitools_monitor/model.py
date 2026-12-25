"""The data that every part of Monitor shares. None always means "not known"."""

from dataclasses import asdict, dataclass, field
from typing import Any

PENDING, RUNNING, COMPLETED = "pending", "running", "completed"
FAILED, CANCELLED, UNKNOWN = "failed", "cancelled", "unknown"

_GROUPS = {
    PENDING: "PENDING REQUEUED REQUEUE_FED REQUEUE_HOLD SPECIAL_EXIT RESV_DEL_HOLD",
    RUNNING: "RUNNING COMPLETING CONFIGURING RESIZING SIGNALING STAGE_OUT STOPPED "
    "SUSPENDED",
    COMPLETED: "COMPLETED",
    FAILED: "FAILED TIMEOUT OUT_OF_MEMORY NODE_FAIL BOOT_FAIL DEADLINE PREEMPTED "
    "LAUNCH_FAILED RECONFIG_FAIL",
    CANCELLED: "CANCELLED REVOKED",
}
_GROUP_OF = {state: name for name, text in _GROUPS.items() for state in text.split()}


@dataclass(slots=True)
class Job:
    """One Slurm job or array task. Times are seconds since 1970."""

    id: str  # As users see it, for example 17, 17_3 or 17_[4-9].
    raw_id: str  # Unique number, also for array tasks.
    name: str = ""
    account: str = ""
    partition: str = ""
    state: str = "UNKNOWN"
    reason: str = ""
    submitted: int | None = None
    started: int | None = None
    ended: int | None = None
    expected_start: int | None = None
    elapsed: int | None = None
    time_limit: int | None = None  # Seconds. None: no limit, or not known.
    nodes: int | None = None
    node_list: str = ""
    requested_cpus: int | None = None
    allocated_cpus: int | None = None
    requested_memory: int | None = None  # Bytes for the whole job.
    allocated_memory: int | None = None
    requested_gpus: int | None = None
    allocated_gpus: int | None = None
    cpu_seconds: float | None = None  # Measured by Slurm.
    max_rss: int | None = None  # Measured: bytes of the largest task.
    max_rss_tasks: int | None = None  # Tasks in the step with this maximum.
    gpu_utilization: float | None = None  # Measured, in percent.
    exit_code: int | None = None
    signal: int | None = None
    out_of_memory: bool = False  # Slurm recorded it for the job or one of its steps.
    cancelled_by: str = ""  # "you" or "another user or an administrator".
    dependency: str = ""
    work_dir: str = ""
    logs: list[str] = field(default_factory=list)
    waiting_tasks: int | None = None  # Array tasks that this entry stands for.
    in_queue: bool = False
    from_accounting: bool = False
    workflow: str = ""  # WorkflowRun.id
    stage: str = ""  # Snakemake rule or Nextflow process.

    @property
    def group(self) -> str:
        return _GROUP_OF.get(self.state, UNKNOWN)

    @property
    def finished(self) -> bool:
        return self.group in (COMPLETED, FAILED, CANCELLED)

    @property
    def label(self) -> str:
        """What the job is to a user: its rule, or else its name."""
        return self.stage or self.name or self.id


@dataclass(slots=True)
class Task:
    """One job of a workflow engine, which can run on Slurm or locally."""

    id: str
    stage: str
    state: str = PENDING
    label: str = ""  # Wildcards or tag.
    slurm_id: str = ""
    earlier_ids: list[str] = field(default_factory=list)  # Failed attempts.
    submitted: int | None = None
    ended: int | None = None
    seconds: float | None = None  # Run time without waiting, if it is known.
    exit_code: int | None = None
    attempts: int = 1
    cached: bool = False
    max_rss: int | None = None
    resources: str = ""  # As declared in the workflow.
    message: str = ""
    logs: list[str] = field(default_factory=list)


@dataclass(slots=True)
class WorkflowRun:
    """One execution of a workflow."""

    id: str
    engine: str
    name: str
    directory: str
    status: str = UNKNOWN
    evidence: str = ""  # Why this status was chosen.
    version: str = ""
    started: int | None = None
    ended: int | None = None
    total: int | None = None  # Expected tasks, if the engine says so.
    done: int = 0
    expected: dict[str, int] = field(default_factory=dict)  # Tasks for each stage.
    tasks: list[Task] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)
    log: str = ""


@dataclass(slots=True)
class Partition:
    name: str
    available: bool
    time_limit: int | None
    node_states: dict[str, int] = field(default_factory=dict)


@dataclass(slots=True)
class Capability:
    """Whether an information source could be used, and what is missing if not."""

    name: str
    available: bool
    detail: str


@dataclass(slots=True)
class Snapshot:
    """Everything that was known at one moment."""

    collected_at: int
    user: str
    cluster: str = ""
    days: int = 7
    jobs: list[Job] = field(default_factory=list)
    workflows: list[WorkflowRun] = field(default_factory=list)
    partitions: list[Partition] = field(default_factory=list)
    capabilities: list[Capability] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    usage_note: str = ""  # Why usage is missing on the whole cluster, if it is.

    @property
    def complete(self) -> bool:
        return not self.warnings


def snapshot_to_dict(snapshot: Snapshot) -> dict[str, Any]:
    return asdict(snapshot)


def snapshot_from_dict(data: dict[str, Any]) -> Snapshot:
    """Rebuild a snapshot that ``snapshot_to_dict`` made."""
    return Snapshot(
        **{
            **data,
            "jobs": [Job(**job) for job in data["jobs"]],
            "workflows": [
                WorkflowRun(**{**run, "tasks": [Task(**task) for task in run["tasks"]]})
                for run in data["workflows"]
            ],
            "partitions": [Partition(**item) for item in data["partitions"]],
            "capabilities": [Capability(**item) for item in data["capabilities"]],
        }
    )
