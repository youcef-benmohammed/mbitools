import os
from collections.abc import Callable
from pathlib import Path

import pytest

from mbitools_storage.filesystem import detect
from mbitools_storage.scanner import Scanner
from mbitools_storage.snapshot import open_snapshot, write_snapshot
from mbitools_storage.summary import Summary, summarize
from mbitools_storage.view import View

Summarizer = Callable[..., Summary]


@pytest.fixture
def tree(tmp_path: Path) -> Path:
    """A small tree with the file types that make size calculations difficult."""
    root = tmp_path / "tree"
    (root / "project" / "raw").mkdir(parents=True)
    (root / "project" / "work" / "ab").mkdir(parents=True)
    (root / "empty").mkdir()
    (root / "project" / "raw" / "reads.fastq.gz").write_bytes(os.urandom(300_000))
    (root / "project" / "notes.txt").write_text("notes")
    (root / "project" / "zero").touch()
    with (root / "project" / "sparse.bam").open("wb") as sparse:
        sparse.truncate(50_000_000)
    linked = root / "project" / "work" / "ab" / "aligned.bam"
    linked.write_bytes(os.urandom(200_000))
    (root / "project" / "aligned.bam").hardlink_to(linked)
    (root / "loop").symlink_to(root)
    (root / "broken").symlink_to("missing")
    os.mkfifo(root / "pipe")
    return root


@pytest.fixture
def scan(tmp_path: Path) -> Summarizer:
    """Scan a directory and return its summary."""
    counter = iter(range(1000))

    def run(root: Path, *, top: int = 100, **options: object) -> Summary:
        path = tmp_path / f"snapshot-{next(counter)}.sqlite"
        name = os.fsencode(root)
        scanner = Scanner(name, detect(name), **options)  # type: ignore[arg-type]
        write_snapshot(path, scanner, dict)
        db = open_snapshot(path)
        try:
            return summarize(View(db), top)
        finally:
            db.close()

    return run
