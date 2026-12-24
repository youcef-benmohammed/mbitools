"""Suggest data to review. A finding is evidence, never proof that data is unneeded."""

import heapq
import re
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from datetime import UTC, datetime
from functools import partial
from itertools import groupby
from operator import itemgetter
from typing import NamedTuple

from mbitools_storage.filetypes import COMPRESSION, classify
from mbitools_storage.view import DAY_NS, Paths, Usage, View

DEFAULT_MIN_SIZE = 1024**2
DEFAULT_OLDER_THAN_DAYS = 365
MANY_FILES = 10_000
SMALL_FILE = 64 * 1024

CATEGORIES = {
    "temporary": "Temporary data",
    "intermediate": "Pipeline and intermediate data",
    "redundant": "Potentially redundant data",
    "optimization": "Storage optimization",
    "archive": "Archive candidates",
    "organization": "Project organization",
}


class Rule(NamedTuple):
    """A kind of finding. ``confidence`` is about the detection, not about safety."""

    id: str
    category: str
    title: str
    confidence: str
    reason: str
    check: str


RULES = {
    rule.id: rule
    for rule in (
        Rule(
            "temporary-directory",
            "temporary",
            "Temporary directories",
            "medium",
            "The name is commonly used for temporary data.",
            "Make sure that no running job uses it and that no result was left in it.",
        ),
        Rule(
            "temporary-file",
            "temporary",
            "Temporary or partial files",
            "medium",
            "The name matches files left by interrupted tools, downloads or crashes.",
            "Make sure that no running job is writing to it.",
        ),
        Rule(
            "cache",
            "temporary",
            "Tool caches",
            "high",
            "The name belongs to a cache that its tool can normally rebuild.",
            "Rebuilding can need time, network access or versions no longer available.",
        ),
        Rule(
            "nextflow-work",
            "intermediate",
            "Nextflow work directories",
            "high",
            "The directory has the layout of Nextflow task directories.",
            "Published results can be symlinks into it, and -resume needs it.",
        ),
        Rule(
            "snakemake-state",
            "intermediate",
            "Snakemake working state",
            "high",
            "Snakemake keeps environments, metadata and shadow copies here.",
            "Snakemake uses it to decide which steps to run again.",
        ),
        Rule(
            "alignment-stage",
            "intermediate",
            "Alignments with a later processing stage",
            "medium",
            "A BAM file with a later stage in its name is in the same directory.",
            "Make sure that the later file is complete and keeps every read you need.",
        ),
        Rule(
            "converted-alignment",
            "redundant",
            "SAM files with a BAM or CRAM version",
            "medium",
            "A BAM or CRAM file with the same base name is in the same directory.",
            "Validate the BAM or CRAM file first; only the names were compared.",
        ),
        Rule(
            "compressed-copy",
            "redundant",
            "Files with a compressed copy",
            "medium",
            "The same name with a compression suffix is in the same directory.",
            "Compare the contents. Some tools need the uncompressed file.",
        ),
        Rule(
            "extracted-archive",
            "redundant",
            "Archives next to an extracted directory",
            "medium",
            "A directory with the name of the archive is next to it.",
            "The directory may be incomplete or changed since extraction.",
        ),
        Rule(
            "converted-sra",
            "redundant",
            "SRA files with FASTQ files",
            "medium",
            "FASTQ files with the same accession are in the same directory.",
            "Check that the FASTQ files are complete and which form you must keep.",
        ),
        Rule(
            "duplicate-candidate",
            "redundant",
            "Files with the same name and size",
            "low",
            "Several files have the same name and size. Contents were not compared.",
            "Compare them with 'mbi-storage duplicates'. Copies can be intentional.",
        ),
        Rule(
            "uncompressed-sequencing",
            "optimization",
            "Uncompressed sequencing files",
            "high",
            "FASTQ, SAM and VCF files are usually much smaller when compressed.",
            "Use a format that your tools read, and verify it before replacing data.",
        ),
        Rule(
            "old-bam",
            "optimization",
            "Old BAM files that could become CRAM",
            "medium",
            "CRAM is usually smaller than BAM for data that is rarely used.",
            "CRAM needs the exact reference sequence to be kept.",
        ),
        Rule(
            "many-small-files",
            "optimization",
            "Directories with many small files",
            "high",
            f"At least {MANY_FILES:,} files that average less than 64 KiB can slow "
            "shared storage and use up file quotas.",
            "Check what reads the files before grouping them in an archive.",
        ),
        Rule(
            "inactive-directory",
            "archive",
            "Directories without recent changes",
            "medium",
            "No file below the directory was modified within the chosen period.",
            "Data can be read without being modified, so ask its owner. Copying tools "
            "can also preserve old dates.",
        ),
        Rule(
            "difficult-name",
            "organization",
            "Names that can break scripts",
            "high",
            "The name has spaces, control characters or bytes that are not UTF-8.",
            "Renaming can break scripts, links and records that use the old name.",
        ),
    )
}


@dataclass(frozen=True, slots=True)
class Finding:
    path: bytes
    usage: Usage
    evidence: str


@dataclass(slots=True)
class RuleFindings:
    """All findings of one rule. ``examples`` holds only the largest ones."""

    rule: Rule
    count: int = 0
    usage: Usage = field(default_factory=Usage)
    examples: list[Finding] = field(default_factory=list)


@dataclass(frozen=True, slots=True)
class Findings:
    metadata: dict[str, object]
    allocation_reported: bool
    unreadable: int
    min_size: int
    older_than_days: int
    rules: list[RuleFindings]


def find(
    view: View,
    *,
    top: int = 20,
    min_size: int = DEFAULT_MIN_SIZE,
    older_than_days: int = DEFAULT_OLDER_THAN_DAYS,
) -> Findings:
    """Apply every rule. Size-based findings below ``min_size`` are left out."""
    collector = _Collector(view, top, min_size)
    claimed = _directory_rules(view, collector)
    cutoff = None
    if view.scan_time_ns is not None:
        cutoff = view.scan_time_ns - older_than_days * DAY_NS
    _file_rules(view, collector, claimed, cutoff)
    _duplicate_candidates(view, collector, claimed, min_size)
    if cutoff is not None:
        _inactive_directories(view, collector, claimed, cutoff)
    errors = "SELECT COUNT(*) FROM omissions WHERE reason = 'error'"
    return Findings(
        metadata=view.metadata,
        allocation_reported=view.allocation_reported,
        unreadable=view.db.execute(errors).fetchone()[0],
        min_size=min_size,
        older_than_days=older_than_days,
        rules=collector.results(),
    )


class _Collector:
    """Count findings, and keep only the largest ones of each rule."""

    def __init__(self, view: View, top: int, min_size: int) -> None:
        self._view = view
        self._top = top
        self._min_size = min_size
        self._found: dict[str, RuleFindings] = {}
        self._heaps: dict[str, list[tuple[int, _Reversed, Finding]]] = {}

    def add(
        self,
        rule_id: str,
        usage: Usage,
        path: Callable[[], bytes],
        evidence: str,
        *,
        any_size: bool = False,
        repeated: bool = False,
    ) -> None:
        """Record a finding. ``repeated`` means that its space is already counted."""
        size = self._view.rank(usage)
        if size < self._min_size and not any_size:
            return
        result = self._found.setdefault(rule_id, RuleFindings(RULES[rule_id]))
        result.count += 1
        if not repeated:
            result.usage.add(usage.files, usage.apparent_bytes, usage.allocated_bytes)
        heap = self._heaps.setdefault(rule_id, [])
        if len(heap) == self._top and size < heap[0][0]:
            return
        finding = Finding(path(), usage, evidence)
        item = (size, _Reversed(finding.path), finding)
        if len(heap) < self._top:
            heapq.heappush(heap, item)
        elif item[:2] > heap[0][:2]:
            heapq.heapreplace(heap, item)

    def results(self) -> list[RuleFindings]:
        for rule_id, result in self._found.items():
            items = [item[2] for item in self._heaps[rule_id]]
            result.examples = sorted(
                items, key=lambda f: (-self._view.rank(f.usage), f.path)
            )
        return [self._found[rule_id] for rule_id in RULES if rule_id in self._found]


class _Reversed(NamedTuple):
    """Order paths backwards, so that a heap drops the last path among equal sizes."""

    path: bytes

    def __lt__(self, other: tuple[bytes, ...]) -> bool:
        return self.path > other[0]

    def __gt__(self, other: tuple[bytes, ...]) -> bool:
        return self.path < other[0]


_HEX_2 = re.compile(rb"[0-9a-f]{2}")
_HEX_30 = re.compile(rb"[0-9a-f]{30}")
_TEMPORARY_DIRECTORY = re.compile(
    rb"\.?(tmp|temp)|tmp\.[A-Za-z0-9]{6,12}|.*_STARtmp", re.IGNORECASE
)
_CACHES = {
    b".cache",
    b"__pycache__",
    b".ipynb_checkpoints",
    b".pytest_cache",
    b".mypy_cache",
    b".ruff_cache",
    b"node_modules",
}


def _directory_rules(view: View, collector: _Collector) -> dict[int, int]:
    """Find whole directories to review.

    Return the position of every directory at or below a finding, with the position of
    that finding. Their contents are not reported again by other rules.
    """
    directories = view.directories
    rows = view.db.execute("SELECT name FROM directories ORDER BY id")
    names = [name for (name,) in rows]
    conda_packages = {
        directories.positions[id]
        for (id,) in view.db.execute(
            "SELECT directory_id FROM files WHERE name = CAST('urls.txt' AS BLOB)"
        )
        if names[directories.positions[id]] == b"pkgs"
    }
    tasks: dict[int, int] = {}
    for position, name in enumerate(names):
        parent = directories.parents[position]
        if parent > 0 and _HEX_30.fullmatch(name) and _HEX_2.fullmatch(names[parent]):
            work = directories.parents[parent]
            tasks[work] = tasks.get(work, 0) + 1

    def rule(position: int) -> str | None:
        if position in tasks:
            return "nextflow-work"
        if position == 0:
            return None  # The user chose this directory, so its name proves nothing.
        name, parent_name = names[position], names[directories.parents[position]]
        if name == b".snakemake":
            return "snakemake-state"
        if (
            name in _CACHES
            or position in conda_packages
            or (name == b"cache" and parent_name in (b".apptainer", b".singularity"))
        ):
            return "cache"
        if _TEMPORARY_DIRECTORY.fullmatch(name):
            return "temporary-directory"
        return None

    claimed: dict[int, int] = {}
    found: dict[int, str] = {}
    for position in range(len(directories)):
        parent = directories.parents[position]
        if parent in claimed:
            claimed[position] = claimed[parent]
        elif rule_id := rule(position):
            claimed[position] = position
            found[position] = rule_id

    raw = _raw_files(view, claimed)
    for position, rule_id in found.items():
        usage = directories.usage(position)
        parts = [f"{usage.files:,} file{'' if usage.files == 1 else 's'}"]
        if position in tasks:
            parts.append(f"{tasks[position]:,} task directories")
        if position in raw:
            parts.append(f"CONTAINS RAW DATA: {raw[position]:,}")
        id = directories.ids[position]
        collector.add(
            rule_id, usage, partial(view.paths.directory, id), ", ".join(parts)
        )
    return claimed


def _raw_files(view: View, claimed: dict[int, int]) -> dict[int, int]:
    """Count raw data files below each finding, to warn about them."""
    counts: dict[int, int] = {}
    if claimed:
        rows = view.db.execute(
            "SELECT directory_id, name FROM files WHERE kind = 'file' AND size > 0"
        )
        for id, name in rows:
            finding = claimed.get(view.directories.positions[id])
            if finding is not None and classify(name).raw:
                counts[finding] = counts.get(finding, 0) + 1
    return counts


class _File(NamedTuple):
    directory_id: int
    name: bytes
    size: int
    allocated: int
    mtime_ns: int | None
    device: int
    inode: int
    nlink: int


_FILES = (
    "SELECT directory_id, name, size, allocated, mtime_ns, device, inode, nlink "
    "FROM files WHERE kind = 'file' "
)

_TEMPORARY_FILE = re.compile(
    rb".*\.(tmp|temp|part|partial|crdownload|swp)"
    rb"|.*\.tmp\.\d+\.(bam|sam|cram)"  # samtools sort
    rb"|core\.\d+|.*~",
    re.IGNORECASE | re.DOTALL,
)
_ARCHIVE = re.compile(rb"(.+)\.(tar(\.(gz|bz2|xz|zst))?|tgz|tbz2|txz|zip)", re.DOTALL)
_STAGE = (
    rb"sort|sorted|dedup|deduped|markdup|markdups|mkdup|md|rmdup|filtered|recal|bqsr"
)
_LATER_STAGE = re.compile(rb"(.+)[._-](" + _STAGE + rb")", re.DOTALL)
_ACCESSION = re.compile(rb"([SED]RR\d+)(_\d+)?\.(fastq|fq)(\.gz)?")


def _file_rules(
    view: View, collector: _Collector, claimed: dict[int, int], cutoff: int | None
) -> None:
    subdirectories: dict[int, set[bytes]] = {}
    for parent_id, name in view.db.execute(
        "SELECT parent_id, name FROM directories WHERE parent_id IS NOT NULL"
    ):
        if _difficult(name):
            _add_difficult_name(view, collector, parent_id, name)
        subdirectories.setdefault(parent_id, set()).add(name)

    seen: set[tuple[str, int, int]] = set()
    rows = map(_File._make, view.db.execute(_FILES + "ORDER BY directory_id, name"))
    for id, group in groupby(rows, key=itemgetter(0)):
        files = list(group)
        _small_files(view, collector, id, files)
        for file in files:
            if _difficult(file.name):
                _add_difficult_name(view, collector, id, file.name)
        if view.directories.positions[id] in claimed:
            continue
        siblings = _Siblings(files, subdirectories.get(id, set()))
        for file in files:
            for rule_id, evidence in _match(file, siblings, cutoff):
                key = (rule_id, file.device, file.inode)
                repeated = file.nlink > 1 and key in seen
                if file.nlink > 1:
                    seen.add(key)
                    evidence += f"; has {file.nlink} hard links"
                collector.add(
                    rule_id,
                    Usage(1, file.size, file.allocated),
                    partial(view.paths.entry, id, file.name),
                    evidence,
                    repeated=repeated,
                )


class _Siblings:
    """Names in one directory, prepared for comparison."""

    def __init__(self, files: list[_File], directories: set[bytes]) -> None:
        self.names = {file.name for file in files if file.size}
        self.directories = directories
        self.accessions = set()
        self.staged = set()
        for name in self.names:
            if match := _ACCESSION.fullmatch(name):
                self.accessions.add(match[1])
            if name.endswith(b".bam"):
                stem = name[:-4]
                while match := _LATER_STAGE.fullmatch(stem):
                    stem = match[1]
                    self.staged.add(stem)


def _match(
    file: _File, siblings: _Siblings, cutoff: int | None
) -> Iterator[tuple[str, str]]:
    """Yield the first rule that applies to a file, with its evidence."""
    name = file.name
    if _TEMPORARY_FILE.fullmatch(name):
        yield "temporary-file", "name only"
        return
    stem, _, suffix = name.rpartition(b".")
    if suffix == b"sam":
        for other in (b".bam", b".cram"):
            if stem + other in siblings.names:
                yield "converted-alignment", f"{other.decode()} file with the same name"
                return
    for compression in COMPRESSION:
        if name + compression in siblings.names:
            yield "compressed-copy", f"{compression.decode()} file with the same name"
            return
    if suffix == b"sra" and stem in siblings.accessions:
        yield "converted-sra", "FASTQ files with the same accession"
        return
    archive = _ARCHIVE.fullmatch(name)
    if archive and archive[1] in siblings.directories:
        yield "extracted-archive", "directory with the same name"
        return
    if suffix == b"bam" and stem in siblings.staged:
        yield "alignment-stage", "BAM file with a later stage in its name"
        return
    kind = classify(name)
    if not kind.compressed and suffix.lower() in (b"fastq", b"fq", b"sam", b"vcf"):
        yield "uncompressed-sequencing", kind.label
    elif (
        suffix == b"bam"
        and cutoff is not None
        and file.mtime_ns is not None
        and file.mtime_ns < cutoff
    ):
        yield "old-bam", "not modified within the chosen period"


def _small_files(
    view: View, collector: _Collector, id: int, files: list[_File]
) -> None:
    if len(files) < MANY_FILES:
        return
    size = sum(file.size for file in files)
    if size < SMALL_FILE * len(files):
        usage = Usage(len(files), size, sum(file.allocated for file in files))
        collector.add(
            "many-small-files",
            usage,
            partial(view.paths.directory, id),
            f"{len(files):,} files directly in it, {size // len(files):,} bytes each "
            "on average",
            any_size=True,
        )


def _difficult(name: bytes) -> bool:
    try:
        text = name.decode("utf-8")
    except UnicodeDecodeError:
        return True
    return not text.isprintable() or " " in text


def _add_difficult_name(
    view: View, collector: _Collector, directory_id: int, name: bytes
) -> None:
    collector.add(
        "difficult-name",
        Usage(),
        partial(view.paths.entry, directory_id, name),
        "name only",
        any_size=True,
    )


def _duplicate_candidates(
    view: View, collector: _Collector, claimed: dict[int, int], min_size: int
) -> None:
    rows = view.db.execute(
        "SELECT name, size FROM files WHERE kind = 'file' AND size >= ? "
        "GROUP BY name, size HAVING COUNT(*) > 1",
        (max(min_size, 1),),
    ).fetchall()
    wanted = set(rows)
    if not wanted:
        return
    groups: dict[tuple[bytes, int], dict[tuple[int, int], _File]] = {}
    for file in map(
        _File._make, view.db.execute(_FILES + "AND size >= ?", (min_size,))
    ):
        position = view.directories.positions[file.directory_id]
        if (file.name, file.size) in wanted and position not in claimed:
            inodes = groups.setdefault((file.name, file.size), {})
            inodes.setdefault((file.device, file.inode), file)
    real = Paths(view.db)
    for (_, size), inodes in groups.items():
        if len(inodes) < 2:
            continue  # Hard links to one file do not use extra space.
        files = sorted(
            inodes.values(), key=lambda f: real.entry(f.directory_id, f.name)
        )
        extra = files[1:]
        usage = Usage(
            len(extra), size * len(extra), sum(file.allocated for file in extra)
        )
        first = files[0]
        others = f"{len(extra)} other file{'s' if len(extra) > 1 else ''}"
        collector.add(
            "duplicate-candidate",
            usage,
            partial(view.paths.entry, first.directory_id, first.name),
            f"{others} with this name and size; sizes shown are for the others",
        )


def _inactive_directories(
    view: View, collector: _Collector, claimed: dict[int, int], cutoff: int
) -> None:
    directories = view.directories
    incomplete = _incomplete(view)
    inactive = bytearray(len(directories))
    for position in range(len(directories)):
        parent = directories.parents[position]
        newest = directories.newest[position]
        if parent >= 0 and inactive[parent]:
            inactive[position] = 1
        elif (
            position not in claimed
            and position not in incomplete
            and 0 < newest < cutoff
        ):
            inactive[position] = 1
            date = datetime.fromtimestamp(newest / 10**9, UTC).date()
            collector.add(
                "inactive-directory",
                directories.usage(position),
                partial(view.paths.directory, directories.ids[position]),
                f"newest file modified on {date}",
            )


def _incomplete(view: View) -> set[int]:
    """Directories that hold something the scan did not see, at any depth."""
    result: set[int] = set()
    for (id,) in view.db.execute("SELECT DISTINCT directory_id FROM omissions"):
        position = view.directories.positions[id]
        while position >= 0 and position not in result:
            result.add(position)
            position = view.directories.parents[position]
    return result
