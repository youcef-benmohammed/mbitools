import re
import stat
from html.parser import HTMLParser
from pathlib import Path

import pytest

from mbitools_storage.cli import main


def report(tree: Path, *options: str) -> str:
    snapshot, output = tree.parent / "s", tree.parent / "report.html"
    assert main(["scan", str(tree), "-o", str(snapshot)]) == 0
    arguments = ["report", str(snapshot), "-o", str(output), "--min-size", "1"]
    assert main([*arguments, *options]) == 0
    assert stat.S_IMODE(output.stat().st_mode) == 0o600
    return output.read_text(encoding="utf-8")


class Tags(HTMLParser):
    """Collect tags, and check that they are balanced."""

    def __init__(self) -> None:
        super().__init__()
        self.open: list[str] = []
        self.seen: set[str] = set()

    def handle_starttag(self, tag: str, attrs: object) -> None:
        self.seen.add(tag)
        if tag not in ("meta", "br"):
            self.open.append(tag)

    def handle_endtag(self, tag: str) -> None:
        assert self.open.pop() == tag


def test_report_has_every_section(tree: Path) -> None:
    (tree / "a.tmp").write_bytes(b"x" * 9000)
    page = report(tree)
    for text in (
        "Directories below the root",
        "File types",
        "Last modification",
        "Owners",
        "Largest files",
        "Temporary or partial files",
        "not data that is safe to delete",
        "reads.fastq.gz",
    ):
        assert text in page
    assert ">project/raw/reads.fastq.gz</td>" in page
    tags = Tags()
    tags.feed(page)
    assert tags.open == []
    widths = [float(w) for w in re.findall(r"width:([\d.]+)%\"", page)]
    assert widths
    assert all(0 <= width <= 100 for width in widths)


def test_names_cannot_add_markup(tree: Path) -> None:
    (tree / "<script>alert(1)<").mkdir()
    (tree / "<script>alert(1)<" / '"><img src=x>.tmp').write_bytes(b"x" * 9000)
    page = report(tree)
    tags = Tags()
    tags.feed(page)
    assert not tags.seen & {"script", "img", "link", "iframe"}
    assert "&lt;script&gt;alert(1)&lt;" in page


def test_page_needs_no_network(tree: Path) -> None:
    page = report(tree)
    assert "default-src 'none'" in page
    assert not re.search(r"https?://|url\(|@import", page)


def test_anonymous_report_hides_names(tree: Path) -> None:
    page = report(tree, "--anonymous")
    for name in ("project", "reads", "aligned", str(tree)):
        assert name not in page
    assert ".fastq.gz" in page


def test_empty_directory(tmp_path: Path) -> None:
    root = tmp_path / "nothing"
    root.mkdir()
    assert "Nothing to review was found" in report(root)


def test_output_is_protected(tree: Path, capsys: pytest.CaptureFixture[str]) -> None:
    report(tree)
    snapshot = str(tree.parent / "s")
    existing = str(tree.parent / "report.html")
    assert main(["report", snapshot, "-o", existing]) == 1
    assert "never replaced" in capsys.readouterr().err
    assert main(["report", snapshot, "-o", str(tree / "r.html")]) == 1
    assert "must be outside" in capsys.readouterr().err
