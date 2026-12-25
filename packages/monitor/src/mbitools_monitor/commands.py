"""Run the few external commands that Monitor needs. All of them only read."""

import os
import subprocess

# Nothing else can be run: every entry is a query that changes nothing.
ALLOWED = (
    ("squeue",),
    ("sacct",),
    ("sinfo",),
    ("scontrol", "show", "config"),
)
_PERSONAL_DEFAULTS = ("SQUEUE_", "SACCT_", "SINFO_", "SCONTROL_")


class CommandError(Exception):
    """A command gave no usable answer. ``kind`` says why."""

    def __init__(self, kind: str, message: str) -> None:
        super().__init__(message)
        self.kind = kind


def run(command: list[str], timeout: float) -> str:
    """Run an allowed command and return its output."""
    if not any(command[: len(allowed)] == list(allowed) for allowed in ALLOWED):
        raise ValueError(f"not an allowed command: {command[0]}")
    # The user's own settings, such as SQUEUE_FORMAT, would change the output.
    environment = {
        name: value
        for name, value in os.environ.items()
        if not name.startswith(_PERSONAL_DEFAULTS)
    }
    environment["SLURM_TIME_FORMAT"] = "%s"
    environment["SLURM_BITSTR_LEN"] = "0"  # Do not shorten lists of array tasks.
    try:
        done = subprocess.run(  # noqa: S603
            command,
            stdin=subprocess.DEVNULL,
            capture_output=True,
            timeout=timeout,
            env=environment,
        )
    except FileNotFoundError:
        raise CommandError("missing", f"{command[0]} is not installed here") from None
    except PermissionError:
        raise CommandError("denied", f"{command[0]} may not be run") from None
    except subprocess.TimeoutExpired:
        message = f"{command[0]} gave no answer in {timeout:g} seconds"
        raise CommandError("timeout", message) from None
    except OSError as error:
        message = f"{command[0]} could not be run: {error.strerror}"
        raise CommandError("failed", message) from None
    if done.returncode != 0:
        lines = done.stderr.decode(errors="replace").strip().splitlines()
        detail = lines[0] if lines else f"status {done.returncode}"
        raise CommandError("failed", f"{command[0]} failed: {detail[:300]}")
    return done.stdout.decode(errors="replace")
