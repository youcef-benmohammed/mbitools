import pytest

from mbitools_storage.filetypes import classify, known_suffix


@pytest.mark.parametrize(
    ("name", "label", "raw"),
    [
        (b"S1_R1.fastq.gz", "FASTQ, compressed", True),
        (b"S1.FQ", "FASTQ", True),
        (b"S1.sorted.bam", "BAM", False),
        (b"S1.bam.bai", "Alignment or variant index", False),
        (b"calls.g.vcf.gz", "VCF/BCF, compressed", False),
        (b"data.tar.gz", "Archive, compressed", False),
        (b"notes.gz", "Other, compressed", False),
        (b"run.pod5", "Nanopore signal", True),
        (b"README", "Other", False),
        (b".bam", "Other", False),
        (b"odd\xff.bam", "BAM", False),
    ],
)
def test_classify(name: bytes, label: str, raw: bool) -> None:
    kind = classify(name)
    assert (kind.label, kind.raw) == (label, raw)


def test_known_suffix_hides_unknown_text() -> None:
    assert known_suffix(b"patient.fastq.gz") == b".fastq.gz"
    assert known_suffix(b"x.patient") == b""
    assert known_suffix(b"x.patient.gz") == b".gz"
