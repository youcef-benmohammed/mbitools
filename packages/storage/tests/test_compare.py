import json
from contextlib import closing
from pathlib import Path

from mbitools_storage.compare import Comparison, compare
from mbitools_storage.filesystem import detect
from mbitools_storage.output import compare_json, compare_text, compare_tsv
from mbitools_storage.scanner import Scanner
from mbitools_storage.snapshot import open_snapshot, write_snapshot
from mbitools_storage.view import View


def snapshot(tree: Path, name: str, **metadata: object) -> Path:
    path = tree.parent / name
    scanner = Scanner(bytes(tree), detect(bytes(tree)))
    write_snapshot(path, scanner, lambda: metadata)
    return path


def comparison(
    before: Path, after: Path, *, depth: int = 3, top: int = 20
) -> Comparison:
    with closing(open_snapshot(before)) as a, closing(open_snapshot(after)) as b:
        return compare(View(a), View(b), depth=depth, top=top)


def test_reports_new_removed_and_changed_directories(tree: Path) -> None:
    before = snapshot(tree, "before", started_at="2026-01-01")
    (tree / "empty").rmdir()
    (tree / "new" / "deep").mkdir(parents=True)
    (tree / "new" / "deep" / "x").write_bytes(b"x" * 9_000_000)
    (tree / "project" / "raw" / "y").write_bytes(b"x" * 500_000)
    after = snapshot(tree, "after", started_at="2026-02-01")

    result = comparison(before, after)
    assert result.warnings == []
    assert [c.path for c in result.changes] == [
        b"new",
        b"new/deep",
        b"project",
        b"project/raw",
        b"empty",
    ]
    lines = compare_tsv(result).split("\n")
    assert lines[1].startswith(".\tchanged\t")
    assert lines[2].split("\t")[1:2] == ["new"]
    assert lines[-1].split("\t")[1] == "removed"
    assert lines[2].split("\t")[3:] == ["9000000", "1"]
    text = compare_text(result)
    assert "+8.6 MiB" in text
    assert "(removed)" in text
    changes = json.loads(compare_json(result))["changes"]
    assert changes[0]["before"] is None

    limited = comparison(before, after, depth=1, top=1)
    assert limited.changed_count == 3
    assert "... and 2 more" in compare_text(limited)


def test_same_snapshot_has_no_changes(tree: Path) -> None:
    path = snapshot(tree, "s")
    assert comparison(path, path).changes == []


def test_warns_when_snapshots_are_not_comparable(tree: Path) -> None:
    before = snapshot(tree, "a", started_at="2026-02-01", exclude=["x"])
    other = tree.rename(tree.parent / "other")
    after = snapshot(other, "b", started_at="2026-01-01")
    assert len(comparison(before, after).warnings) == 3
