"""Recognize scientific file types from file names."""

from typing import NamedTuple


class FileType(NamedTuple):
    """A file type. ``raw`` marks data that analysis cannot recreate."""

    label: str
    raw: bool = False
    compressed: bool = False


OTHER = FileType("Other")

COMPRESSION = (b".gz", b".bgz", b".bz2", b".xz", b".zst")

_RAW = {
    "FASTQ": ".fastq .fq",
    "SRA": ".sra",
    "Nanopore signal": ".fast5 .pod5 .blow5 .slow5",
    "Illumina BCL": ".bcl .cbcl",
}
_DERIVED = {
    "SAM": ".sam",
    "BAM": ".bam",
    "CRAM": ".cram",
    "Alignment or variant index": ".bai .csi .crai .tbi .gzi .fai",
    "VCF/BCF": ".vcf .gvcf .bcf",
    "FASTA": ".fasta .fa .fna .faa .ffn",
    "Annotation": ".gtf .gff .gff3 .bed .narrowpeak .broadpeak",
    "Signal track": ".bw .bigwig .bedgraph .bdg .wig .bb .bigbed",
    "Aligner index": ".bwt .sa .pac .amb .ann .bt2 .bt2l .ebwt .ht2 .ht2l .mmi",
    "HDF5 or AnnData": ".h5 .hdf5 .h5ad .h5mu .loom",
    "R data": ".rds .rda .rdata",
    "NumPy": ".npy .npz",
    "Matrix": ".mtx",
    "Table": ".csv .tsv .xlsx .parquet",
    "Text": ".txt .md .log .out .err",
    "Structured text": ".json .yaml .yml .xml .toml",
    "Report": ".html .pdf",
    "Image": ".png .jpg .jpeg .svg .tif .tiff",
    "Container image": ".sif .simg",
    "Archive": ".tar .tgz .tbz2 .txz .zip .7z .rar",
    "Code": ".py .r .sh .nf .smk .ipynb .pl .c .cpp .h .java .js .rmd .qmd",
    "Library or bytecode": ".so .a .o .pyc .jar",
}
_BY_SUFFIX = {
    suffix.encode(): FileType(label, raw)
    for table, raw in ((_RAW, True), (_DERIVED, False))
    for label, suffixes in table.items()
    for suffix in suffixes.split()
}


def _suffix(name: bytes) -> bytes:
    dot = name.rfind(b".")
    return name[dot:] if dot > 0 else b""


def classify(name: bytes) -> FileType:
    """Return the type of a file, looking inside a compression suffix."""
    lower = name.lower()
    suffix = _suffix(lower)
    if suffix in COMPRESSION:
        inner = _BY_SUFFIX.get(_suffix(lower[: -len(suffix)]), OTHER)
        return FileType(f"{inner.label}, compressed", inner.raw, True)
    return _BY_SUFFIX.get(suffix, OTHER)


def known_suffix(name: bytes) -> bytes:
    """Return the part of the name that shows its type, or an empty value."""
    lower = name.lower()
    suffix = _suffix(lower)
    if suffix in COMPRESSION:
        inner = _suffix(lower[: -len(suffix)])
        return (inner if inner in _BY_SUFFIX else b"") + suffix
    return suffix if suffix in _BY_SUFFIX else b""
