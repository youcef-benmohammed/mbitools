import base64
import json

import pytest

from mbitools_storage.output import (
    human_size,
    printable,
    summary_json,
    summary_text,
    summary_tsv,
)
from mbitools_storage.summary import OmittedPath, OwnerUsage, PathUsage, Summary
from mbitools_storage.view import Usage

HOSTILE = b"/data/\x1b[31m\ttab\nline\\\xff\xe2\x80\xae"


@pytest.fixture
def summary() -> Summary:
    usage = Usage(1, 10, 512)
    return Summary(
        metadata={"root": "/data\x1b[2J", "filesystem_type": "nfs\x1b4"},
        total=usage,
        maybe_offline=Usage(1, 10**6, 0),
        directory_count=1,
        allocation_reported=False,
        omission_counts={"error": 5, "boundary": 0, "excluded": 0},
        omissions=[OmittedPath(HOSTILE, "error", "\x1b\t")],
        project_count=0,
        projects=[],
        types=[],
        ages=[],
        directories=[PathUsage(b"/data", usage)],
        files=[PathUsage(HOSTILE, usage)],
        owners=[OwnerUsage(1000, "eve\x1b[2J\t", usage)],
    )


def test_printable_escapes_control_bidi_and_invalid_characters() -> None:
    expected = r"/data/\x1b[31m\ttab\nline\\\xff\u202e"
    assert printable(HOSTILE) == expected
    assert printable("/données/é".encode()) == "/données/é"


def test_text_and_tsv_do_not_contain_raw_control_characters(summary: Summary) -> None:
    for text in (summary_text(summary), summary_tsv(summary)):
        assert "\x1b" not in text
        assert "\u202e" not in text
    assert all(line.count("\t") == 5 for line in summary_tsv(summary).split("\n"))


def test_text_warns_about_limits(summary: Summary) -> None:
    text = summary_text(summary)
    assert "results are incomplete" in text
    assert "reported no allocated space" in text
    assert "... and 4 more" in text


def test_json_keeps_exact_paths(summary: Summary) -> None:
    document = json.loads(summary_json(summary))
    assert document["format_version"] == 1
    assert document["largest_directories"][0]["path"] == "/data"
    assert "path_base64" not in document["largest_directories"][0]
    encoded = document["largest_files"][0]["path_base64"]
    assert base64.b64decode(encoded) == HOSTILE


@pytest.mark.parametrize(
    ("size", "expected"),
    [
        (0, "0 B"),
        (1023, "1023 B"),
        (1024, "1.0 KiB"),
        (1024**2 - 1, "1.0 MiB"),
        (5 * 1024**4, "5.0 TiB"),
        (2 * 1024**6, "2.0 EiB"),
    ],
)
def test_human_size(size: int, expected: str) -> None:
    assert human_size(size) == expected
