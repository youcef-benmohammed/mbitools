"""Read and write the units of Slurm and the workflow engines."""

import re
from datetime import datetime

_NOTHING = {"", "n/a", "none", "unknown", "(null)", "invalid", "not_set"}
_NO_LIMIT = 365 * 86400  # Some versions show an unlimited partition as 365 days.
_UNITS = {"": 1, "K": 1024, "M": 1024**2, "G": 1024**3, "T": 1024**4, "P": 1024**5}
_SIZE = re.compile(r"([\d.]+)\s*([KMGTP]?)i?B?", re.IGNORECASE)
_DURATION = re.compile(r"(?:(\d+)-)?(?:(\d+):)?(\d+):(\d+(?:\.\d+)?)")
_WORDS = re.compile(r"([\d.]+)\s*(ms|s|m|h|d)")
_SECONDS = {"ms": 0.001, "s": 1, "m": 60, "h": 3600, "d": 86400}


def is_nothing(text: str) -> bool:
    return text.strip().lower() in _NOTHING


def parse_int(text: str) -> int | None:
    text = text.strip()
    return int(text) if text.isascii() and text.isdigit() else None


def parse_time(text: str) -> int | None:
    """Read seconds since 1970, or a local time such as 2026-01-31T12:00:00."""
    seconds = parse_int(text)
    if seconds is not None:
        return seconds or None
    try:
        return int(datetime.fromisoformat(text.strip()).timestamp())
    except (ValueError, OverflowError):
        return None


def parse_duration(text: str) -> float | None:
    """Read [days-][hours:]minutes:seconds, and the form 1h 2m 3s."""
    match = _DURATION.fullmatch(text.strip())
    if match:
        days, hours, minutes, seconds = match.groups()
        total = int(days or 0) * 86400 + int(hours or 0) * 3600
        return total + int(minutes) * 60 + float(seconds)
    parts = _WORDS.findall(text)
    if not parts or _WORDS.sub("", text).strip():
        return None
    try:
        return sum(float(number) * _SECONDS[unit] for number, unit in parts)
    except ValueError:
        return None


def parse_limit(text: str) -> int | None:
    """Read a time limit in seconds. None means no limit, or not known."""
    seconds = parse_duration(text)
    return None if seconds is None or seconds >= _NO_LIMIT else int(seconds)


def parse_size(text: str) -> int | None:
    match = _SIZE.fullmatch(text.strip())
    if not match:
        return None
    try:
        return int(float(match[1]) * _UNITS[match[2].upper()])
    except ValueError:
        return None


def parse_resources(text: str) -> dict[str, str]:
    """Read a list such as cpu=2,mem=4G,gres/gpu:a100=1."""
    pairs = (item.partition("=") for item in text.split(",") if "=" in item)
    return {key.strip(): value.strip() for key, _, value in pairs}


def count_gpus(resources: dict[str, str]) -> int | None:
    """GPUs in a resource list, or None if the list is empty."""
    if not resources:
        return None
    if "gres/gpu" in resources:
        return parse_int(resources["gres/gpu"])
    typed = [v for key, v in resources.items() if key.startswith("gres/gpu:")]
    return sum(parse_int(value) or 0 for value in typed)


def count_tasks(array: str) -> int | None:
    """Count the tasks in an array list such as 1-10:2,15%4."""
    count = 0
    for part in array.partition("%")[0].split(","):
        match = re.fullmatch(r"(\d+)(?:-(\d+)(?::(\d+))?)?", part.strip())
        if not match:
            return None
        first, last, step = int(match[1]), int(match[2] or match[1]), int(match[3] or 1)
        if step < 1 or last < first:
            return None
        count += (last - first) // step + 1
    return count


def human_size(size: float | None) -> str:
    if size is None:
        return "-"
    for unit in ("B", "KiB", "MiB", "GiB", "TiB"):
        if size < 1024 or unit == "TiB":
            break
        size /= 1024
    return f"{size:.0f} B" if unit == "B" else f"{size:.1f} {unit}"


def human_duration(seconds: float | None) -> str:
    if seconds is None:
        return "-"
    total = int(max(seconds, 0))
    days, rest = divmod(total, 86400)
    hours, rest = divmod(rest, 3600)
    minutes, rest = divmod(rest, 60)
    if days:
        return f"{days}d {hours}h"
    if hours:
        return f"{hours}h {minutes:02}m"
    return f"{minutes}m {rest:02}s" if minutes else f"{rest}s"


def human_time(seconds: int | None) -> str:
    if seconds is None:
        return "-"
    try:
        return datetime.fromtimestamp(seconds).strftime("%Y-%m-%d %H:%M")
    except (ValueError, OverflowError, OSError):
        return "-"
