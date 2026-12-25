import pytest

from mbitools_monitor.units import (
    count_gpus,
    count_tasks,
    human_duration,
    human_size,
    human_time,
    parse_duration,
    parse_int,
    parse_limit,
    parse_resources,
    parse_size,
    parse_time,
)


@pytest.mark.parametrize(
    ("text", "seconds"),
    [
        ("0:09", 9),
        ("1:02:03", 3723),
        ("2-03:04:05", 183845),
        ("00:00.250", 0.25),
        ("1h 2m 3s", 3723),
        ("17.1s", 17.1),
        ("350ms", 0.35),
        ("1d 2h", 93600),
        ("", None),
        ("INVALID", None),
        ("3 cats", None),
        ("1.2.3s", None),
    ],
)
def test_durations(text: str, seconds: float | None) -> None:
    assert parse_duration(text) == pytest.approx(seconds)


@pytest.mark.parametrize(
    ("text", "size"),
    [
        ("4G", 4 * 1024**3),
        ("0", 0),
        ("1.50M", 1572864),
        ("103484K", 105967616),
        ("12 kb", 12288),
        ("16?", None),
        ("", None),
        ("1.2.3G", None),
    ],
)
def test_sizes(text: str, size: int | None) -> None:
    assert parse_size(text) == size


@pytest.mark.parametrize(
    ("array", "count"),
    [("1-500%1", 500), ("1-9:2", 5), ("3,5,7-8", 4), ("1-3,...", None), ("5-1", None)],
)
def test_array_tasks(array: str, count: int | None) -> None:
    assert count_tasks(array) == count


def test_no_limit_is_not_a_number() -> None:
    assert parse_limit("UNLIMITED") is None
    assert parse_limit("infinite") is None
    assert parse_limit("365-00:00:00") is None
    assert parse_limit("30:00") == 1800


def test_times_in_both_forms() -> None:
    assert parse_time("1798207760") == 1798207760
    assert parse_time("2026-12-25T14:09:20") == 1798207760
    assert parse_time("Unknown") is None
    assert parse_time("0") is None
    assert parse_int("٣") is None  # A digit, but not one that Slurm prints.


def test_gpus() -> None:
    assert count_gpus(parse_resources("cpu=2,gres/gpu=3,gres/gpu:a100=3")) == 3
    assert count_gpus(parse_resources("gres/gpu:a100=2,gres/gpu:h100=1")) == 3
    assert count_gpus(parse_resources("cpu=2,mem=4G")) == 0
    assert count_gpus({}) is None


def test_human_forms() -> None:
    assert human_duration(None) == "-"
    assert human_duration(59.9) == "59s"
    assert human_duration(3723) == "1h 02m"
    assert human_duration(200000) == "2d 7h"
    assert human_size(1536) == "1.5 KiB"
    assert human_size(12) == "12 B"
    assert human_time(1798207760) == "2026-12-25 14:09"
    assert human_time(10**20) == "-"
