"""Settings from an optional file, config.toml, in Monitor's directory."""

import tomllib
from dataclasses import dataclass, field, fields
from pathlib import Path

from mbitools_monitor.analysis import Thresholds

DEFAULT_DIRECTORY = "mbi-monitor"


class ConfigError(Exception):
    """The configuration cannot be used."""


@dataclass(slots=True)
class Config:
    """Every setting, with its default."""

    days: int = 7  # Period of the job history to show.
    keep_days: int = 90  # Period to keep in the history file.
    timeout: int = 60  # Seconds to wait for each Slurm command.
    runs: int = 10  # Most recent runs to read in each workflow directory.
    workflows: list[Path] = field(default_factory=list)
    thresholds: Thresholds = field(default_factory=Thresholds)


_LIMITS = {"days": 366, "keep_days": 3660, "timeout": 600, "runs": 1000}


def load(path: Path) -> Config:
    """Read the file, if there is one."""
    try:
        with path.open("rb") as file:
            data = tomllib.load(file)
    except FileNotFoundError:
        return Config()
    except (tomllib.TOMLDecodeError, UnicodeDecodeError) as error:
        raise ConfigError(f"{path}: {error}") from error
    known = {item.name for item in fields(Config)}
    if unknown := sorted(set(data) - known):
        raise ConfigError(f"{path}: unknown setting {unknown[0]}")
    config = Config()
    for name, most in _LIMITS.items():
        if name in data:
            value = data[name]
            if type(value) is not int or not 1 <= value <= most:
                raise ConfigError(f"{path}: {name} must be from 1 to {most}")
            setattr(config, name, value)
    config.workflows = _paths(path, data.get("workflows", []))
    config.thresholds = _thresholds(path, data.get("thresholds", {}))
    return config


def _paths(path: Path, value: object) -> list[Path]:
    if not isinstance(value, list) or not all(isinstance(item, str) for item in value):
        raise ConfigError(f"{path}: workflows must be a list of directories")
    return [Path(item).expanduser() for item in value]


def _thresholds(path: Path, value: object) -> Thresholds:
    if not isinstance(value, dict):
        raise ConfigError(f"{path}: thresholds must be a table")
    if unknown := sorted(set(value) - set(Thresholds.names())):
        raise ConfigError(f"{path}: unknown threshold {unknown[0]}")
    for name, number in value.items():
        if type(number) not in (int, float) or not 0 <= number < 1e9:
            raise ConfigError(f"{path}: {name} must be a positive number")
    return Thresholds(**value)
