import os
from datetime import UTC, datetime
from pathlib import Path

import pytest

from mbitools_storage.filesystem import detect
from mbitools_storage.findings import RULES, Findings, find
from mbitools_storage.output import findings_json, findings_text, findings_tsv
from mbitools_storage.scanner import Scanner
from mbitools_storage.snapshot import open_snapshot, write_snapshot
from mbitools_storage.view import View

KIB = 1024
HASH = "0123456789abcdef0123456789abcd"


@pytest.fixture
def root(tmp_path: Path) -> Path:
    path = tmp_path / "project"
    path.mkdir()
    return path


def write(path: Path, size: int = 8 * KIB, *, age_days: float = 0) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(os.urandom(size))
    if age_days:
        time = datetime.now(UTC).timestamp() - age_days * 86_400
        os.utime(path, (time, time))
    return path


def findings(
    root: Path,
    *,
    anonymous: bool = False,
    top: int = 20,
    min_size: int = KIB,
    older_than_days: int = 365,
) -> Findings:
    snapshot = root.parent / f"snapshot-{len(list(root.parent.iterdir()))}"
    name = bytes(root)
    started = datetime.now(UTC).isoformat()
    write_snapshot(
        snapshot,
        Scanner(name, detect(name)),
        lambda: {"root": str(root), "started_at": started},
    )
    db = open_snapshot(snapshot)
    try:
        return find(
            View(db, anonymous=anonymous),
            top=top,
            min_size=min_size,
            older_than_days=older_than_days,
        )
    finally:
        db.close()


def paths(root: Path, older_than_days: int = 365) -> dict[str, set[str]]:
    """Return the relative paths found by each rule."""
    return {
        group.rule.id: {
            os.path.relpath(os.fsdecode(f.path), root) for f in group.examples
        }
        for group in findings(root, older_than_days=older_than_days).rules
    }


def test_clean_project_has_no_findings(root: Path) -> None:
    for name in (
        "raw/S1_R1.fastq.gz",
        "raw/S1_R2.fastq.gz",
        "results/S1.bam",
        "results/S1.bam.bai",
        "results/temperature.csv",
        "results/template/core.py",
        "src/ab/helper.py",
    ):
        write(root / name)
    assert paths(root) == {}


def test_nextflow_work_directory(root: Path) -> None:
    for prefix in ("ab", "0f"):
        write(root / "run" / "work" / prefix / HASH / "out.bam")
    write(root / "run" / "results" / "out.bam", 5 * KIB)
    result = findings(root).rules
    assert [group.rule.id for group in result] == ["nextflow-work"]
    finding = result[0].examples[0]
    assert finding.path == bytes(root / "run" / "work")
    assert finding.evidence == "2 files, 2 task directories"
    assert finding.usage.apparent_bytes == 16 * KIB


def test_nextflow_layout_needs_both_levels(root: Path) -> None:
    write(root / "ab" / "0123" / "x.bam")
    write(root / "abc" / HASH / "y.bam")
    assert paths(root) == {}


def test_scan_root_can_be_a_work_directory_but_not_a_temporary_one(
    tmp_path: Path,
) -> None:
    temporary = tmp_path / "tmp"
    write(temporary / "a.bam")
    assert paths(temporary) == {}
    write(temporary / "ab" / HASH / "b.bam")
    assert paths(temporary) == {"nextflow-work": {"."}}


def test_snakemake_state_and_caches(root: Path) -> None:
    write(root / ".snakemake" / "conda" / "env" / "lib.so")
    write(root / ".cache" / "pip" / "x")
    write(root / ".apptainer" / "cache" / "image.sif")
    write(root / "cache" / "mine.bam")
    write(root / "conda" / "pkgs" / "urls.txt")
    write(root / "other" / "pkgs" / "data.csv")
    assert paths(root) == {
        "snakemake-state": {".snakemake"},
        "cache": {".cache", ".apptainer/cache", "conda/pkgs"},
    }


def test_only_the_topmost_directory_is_reported(root: Path) -> None:
    write(root / "tmp" / "tmp" / "work" / "x.tmp")
    write(root / "tmp" / "y.sam")
    assert paths(root) == {"temporary-directory": {"tmp"}}


def test_raw_data_in_temporary_directories_is_pointed_out(root: Path) -> None:
    write(root / "tmp" / "deep" / "S1.fastq.gz")
    (root / "tmp" / "empty.fastq").touch()
    evidence = findings(root).rules[0].examples[0].evidence
    assert evidence == "2 files, CONTAINS RAW DATA: 1"


def test_temporary_files(root: Path) -> None:
    names = {"a.tmp", "b.bam.tmp.0001.bam", "core.12345", "c.part", "d~", ".e.swp"}
    for name in names | {"core.py", "core.genome", "party", "x.tmp.bam"}:
        write(root / name)
    assert paths(root) == {"temporary-file": names}


def test_redundant_pairs(root: Path) -> None:
    for name in (
        "S1.sam",
        "S1.bam",
        "genome.fa",
        "genome.fa.gz",
        "S2.bam",
        "S2.sorted.markdup.bam",
        "SRR123.sra",
        "SRR123_1.fastq.gz",
        "SRR999.sra",
        "ref.tar.gz",
        "ref/genome.txt",
        "alone.tar.gz",
    ):
        write(root / name)
    assert paths(root) == {
        "converted-alignment": {"S1.sam"},
        "compressed-copy": {"genome.fa"},
        "alignment-stage": {"S2.bam"},
        "converted-sra": {"SRR123.sra"},
        "extracted-archive": {"ref.tar.gz"},
    }


def test_empty_counterpart_is_not_evidence(root: Path) -> None:
    write(root / "S1.sam")
    (root / "S1.bam").touch()
    write(root / "S2.bam")
    (root / "S2.sorted.bam").touch()
    assert paths(root) == {"uncompressed-sequencing": {"S1.sam"}}


def test_uncompressed_sequencing_files(root: Path) -> None:
    for name in ("a.fastq", "b.fq", "c.vcf", "d.sam", "e.fastq.gz", "f.fa", "g.bcf"):
        write(root / name)
    assert paths(root) == {
        "uncompressed-sequencing": {"a.fastq", "b.fq", "c.vcf", "d.sam"}
    }


def test_old_bam_and_inactive_directories(root: Path) -> None:
    write(root / "old" / "deep" / "a.bam", age_days=500)
    write(root / "mixed" / "b.bam", age_days=500)
    write(root / "mixed" / "c.csv")
    write(root / "recent" / "d.bam", age_days=300)
    (root / "empty").mkdir()
    assert paths(root) == {
        "old-bam": {"old/deep/a.bam", "mixed/b.bam"},
        "inactive-directory": {"old"},
    }
    assert "recent" in paths(root, older_than_days=200)["inactive-directory"]


def test_partly_read_directories_are_not_called_inactive(
    root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    write(root / "old" / "a.csv", age_days=500)
    write(root / "old" / "closed" / "b.csv")
    write(root / "old" / "open" / "c.csv", age_days=500)
    original = os.open

    def refuse(path: bytes, flags: int, mode: int = 0o777) -> int:
        if path == bytes(root / "old" / "closed"):
            raise PermissionError(13, "denied")
        return original(path, flags, mode)

    monkeypatch.setattr("mbitools_storage.scanner.os.open", refuse)
    assert paths(root) == {"inactive-directory": {"old/open"}}


def test_duplicate_candidates(root: Path) -> None:
    write(root / "a" / "genome.fa")
    write(root / "b" / "genome.fa")
    write(root / "c" / "genome.fa")
    write(root / "d" / "genome.fa", 9 * KIB)
    write(root / "a" / "linked.csv")
    (root / "b" / "linked.csv").hardlink_to(root / "a" / "linked.csv")
    group = findings(root).rules[0]
    assert group.rule.id == "duplicate-candidate"
    assert group.count == 1
    assert group.examples[0].path == bytes(root / "a" / "genome.fa")
    assert group.usage.files == 2
    assert group.usage.apparent_bytes == 16 * KIB


def test_hard_links_are_counted_once_and_mentioned(root: Path) -> None:
    write(root / "a.fastq")
    (root / "b.fastq").hardlink_to(root / "a.fastq")
    group = findings(root).rules[0]
    assert (group.count, group.usage.files) == (2, 1)
    assert all("2 hard links" in f.evidence for f in group.examples)


def test_many_small_files(root: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("mbitools_storage.findings.MANY_FILES", 5)
    for number in range(5):
        write(root / "small" / f"{number}.txt", 10)
        write(root / "large" / f"{number}.txt", 70 * KIB)
    assert paths(root) == {"many-small-files": {"small"}}


def test_difficult_names(root: Path) -> None:
    write(root / "my data" / "ok.csv")
    write(root / "line\nbreak.csv")
    write(root / os.fsdecode(b"latin\xe9.csv"))
    write(root / "données.csv")
    assert findings(root).rules[0].count == 3


def test_small_items_are_left_out_and_lists_are_limited(root: Path) -> None:
    for number in range(9):
        write(root / f"{number}.tmp", (number + 1) * 4 * KIB)
    write(root / "tiny.tmp", 10)
    group = findings(root, top=3, min_size=5 * KIB).rules[0]
    assert group.count == 8
    assert [f.path[-5:] for f in group.examples] == [b"8.tmp", b"7.tmp", b"6.tmp"]


def test_equal_sizes_are_listed_by_path(root: Path) -> None:
    for name in "gcafdbe":
        write(root / f"{name}.tmp")
    group = findings(root, top=3).rules[0]
    assert [f.path[-5:] for f in group.examples] == [b"a.tmp", b"b.tmp", b"c.tmp"]


def test_anonymous_output_hides_names(root: Path) -> None:
    private = "patient42"
    write(root / private / f"{private}.sam")
    write(root / private / f"{private}.bam")
    write(root / private / "copy" / f"{private}.bam")
    write(root / f"{private} x" / f"{private}.{private}", age_days=900)
    result = findings(root, anonymous=True)
    assert len(result.rules) == 4
    for text in (findings_text(result), findings_json(result), findings_tsv(result)):
        assert private not in text
        assert root.name not in text
        assert ".sam" in text


def test_formats_state_the_limits(root: Path) -> None:
    write(root / "a.tmp")
    result = findings(root)
    text = findings_text(result)
    assert "not data that is safe to delete" in text
    assert "Temporary or partial files: 1, 8.0 KiB (medium confidence)" in text
    assert RULES["temporary-file"].check in text
    assert findings_tsv(result).count("\n") == 1
    assert '"confidence": "medium"' in findings_json(result)


def test_every_rule_is_documented() -> None:
    for rule in RULES.values():
        assert rule.reason.endswith(".")
        assert rule.check.endswith(".")
        assert rule.confidence in {"low", "medium", "high"}
