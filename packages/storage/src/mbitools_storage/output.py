"""Present results as text, JSON or TSV.

File names are untrusted: they can contain control characters or invalid UTF-8.
"""

import base64
import json
from collections.abc import Iterator, Sequence
from datetime import UTC, datetime

from mbitools_storage.findings import CATEGORIES, Findings
from mbitools_storage.summary import Summary
from mbitools_storage.view import Usage


def printable(path: bytes) -> str:
    """Escape backslashes, invalid UTF-8 and non-printable characters."""
    characters = []
    for character in path.decode("utf-8", "surrogateescape"):
        code = ord(character)
        if character == "\\":
            characters.append("\\\\")
        elif 0xDC80 <= code <= 0xDCFF:
            characters.append(f"\\x{code - 0xDC00:02x}")
        elif character.isprintable():
            characters.append(character)
        else:
            characters.append(character.encode("unicode_escape").decode("ascii"))
    return "".join(characters)


def _clean(value: object) -> str:
    """Escape a value from a snapshot, which may come from someone else."""
    return printable(str(value).encode("utf-8", "surrogatepass"))


def human_size(size: int) -> str:
    """Format bytes with binary units."""
    if size < 1024:
        return f"{size} B"
    value = float(size)
    for unit in ("KiB", "MiB", "GiB", "TiB", "PiB"):
        value /= 1024
        if value < 1023.95:
            return f"{value:.1f} {unit}"
    return f"{value / 1024:.1f} EiB"


def _json_path(path: bytes) -> dict[str, str]:
    try:
        return {"path": path.decode("utf-8")}
    except UnicodeDecodeError:
        # JSON cannot hold these bytes, so also provide them exactly.
        encoded = base64.b64encode(path).decode("ascii")
        return {"path": printable(path), "path_base64": encoded}


def _json_usage(usage: Usage) -> dict[str, int]:
    return {
        "files": usage.files,
        "apparent_bytes": usage.apparent_bytes,
        "allocated_bytes": usage.allocated_bytes,
    }


def _date(time_ns: int | None) -> str | None:
    if time_ns is None:
        return None
    return datetime.fromtimestamp(time_ns / 10**9, UTC).date().isoformat()


def _json(kind: str, metadata: dict[str, object], content: dict[str, object]) -> str:
    header = {"format": f"mbitools-storage-{kind}", "format_version": 1}
    return json.dumps({**header, "scan": metadata, **content}, indent=2)


def summary_json(summary: Summary) -> str:
    """Format a summary as versioned JSON."""
    content: dict[str, object] = {
        "allocation_reported": summary.allocation_reported,
        "total": {
            "directories": summary.directory_count,
            **_json_usage(summary.total),
        },
        "omission_counts": summary.omission_counts,
        "omissions": [
            {**_json_path(o.path), "reason": o.reason, "detail": o.detail}
            for o in summary.omissions
        ],
        "project_count": summary.project_count,
        "projects": [
            {
                **_json_path(p.path),
                **_json_usage(p.usage),
                "newest_file": _date(p.newest_ns),
            }
            for p in summary.projects
        ],
        "largest_directories": [
            {**_json_path(d.path), **_json_usage(d.usage)} for d in summary.directories
        ],
        "largest_files": [
            {
                **_json_path(f.path),
                "apparent_bytes": f.usage.apparent_bytes,
                "allocated_bytes": f.usage.allocated_bytes,
            }
            for f in summary.files
        ],
        "types": [{"type": t.label, **_json_usage(t.usage)} for t in summary.types],
        "ages": [{"age": a.label, **_json_usage(a.usage)} for a in summary.ages],
        "owners": [
            {"uid": o.uid, "name": o.name, **_json_usage(o.usage)}
            for o in summary.owners
        ],
    }
    return _json("summary", summary.metadata, content)


def findings_json(findings: Findings) -> str:
    """Format findings as versioned JSON."""
    content: dict[str, object] = {
        "allocation_reported": findings.allocation_reported,
        "unreadable_items": findings.unreadable,
        "min_size_bytes": findings.min_size,
        "older_than_days": findings.older_than_days,
        "rules": [
            {
                **group.rule._asdict(),
                "count": group.count,
                "total": _json_usage(group.usage),
                "findings": [
                    {
                        **_json_path(f.path),
                        **_json_usage(f.usage),
                        "evidence": f.evidence,
                    }
                    for f in group.examples
                ],
            }
            for group in findings.rules
        ],
    }
    return _json("findings", findings.metadata, content)


def _tsv(header: str, rows: Sequence[Sequence[object]]) -> str:
    lines = [header.replace(" ", "\t")]
    lines += ["\t".join("" if v is None else str(v) for v in row) for row in rows]
    return "\n".join(lines)


def _numbers(usage: Usage) -> tuple[int, int, int]:
    return usage.files, usage.apparent_bytes, usage.allocated_bytes


def summary_tsv(summary: Summary) -> str:
    """Format as one table. Paths use the same escaping as text output."""
    none = (None, None, None)
    rows: list[tuple[object, ...]] = [
        ("total", None, *_numbers(summary.total), None),
        *(
            ("project", printable(p.path), *_numbers(p.usage), _date(p.newest_ns))
            for p in summary.projects
        ),
        *(
            ("directory", printable(d.path), *_numbers(d.usage), None)
            for d in summary.directories
        ),
        *(("file", printable(f.path), *_numbers(f.usage), None) for f in summary.files),
        *(("type", t.label, *_numbers(t.usage), None) for t in summary.types),
        *(("age", a.label, *_numbers(a.usage), None) for a in summary.ages),
        *(
            ("owner", o.uid, *_numbers(o.usage), _clean(o.name or ""))
            for o in summary.owners
        ),
        *(
            (_clean(o.reason), printable(o.path), *none, _clean(o.detail))
            for o in summary.omissions
        ),
    ]
    header = "section item files apparent_bytes allocated_bytes detail"
    return _tsv(header, rows)


def findings_tsv(findings: Findings) -> str:
    """Format as one row per listed finding."""
    rows = [
        (
            group.rule.category,
            group.rule.id,
            group.rule.confidence,
            printable(finding.path),
            *_numbers(finding.usage),
            finding.evidence,
        )
        for group in findings.rules
        for finding in group.examples
    ]
    header = (
        "category rule confidence path files apparent_bytes allocated_bytes evidence"
    )
    return _tsv(header, rows)


NO_ALLOCATION = (
    "This filesystem reported no allocated space for any file, so items are ordered "
    "by apparent size."
)
INCOMPLETE = "Some items could not be read, so the results are incomplete."
FINDINGS_NOTICE = (
    "These are suggestions to review, not data that is safe to delete.",
    "Groups can overlap, so do not add their sizes together.",
)


def summary_text(summary: Summary) -> str:
    """Format a summary for a terminal."""
    return "\n".join(_summary_lines(summary))


def _header(metadata: dict[str, object]) -> Iterator[str]:
    yield f"Root:         {_clean(metadata.get('root'))}"
    yield f"Filesystem:   {_clean(metadata.get('filesystem_type') or 'unknown')}"
    started, finished = metadata.get("started_at"), metadata.get("finished_at")
    yield f"Scanned:      {_clean(started)} to {_clean(finished)}"


def _summary_lines(summary: Summary) -> Iterator[str]:
    total, counts = summary.total, summary.omission_counts
    yield from _header(summary.metadata)
    yield (
        f"Entries:      {total.files:,} files, {summary.directory_count:,} directories"
    )
    yield f"Allocated:    {human_size(total.allocated_bytes)}"
    yield f"Apparent:     {human_size(total.apparent_bytes)}"
    yield (
        f"Not included: {counts['error']:,} errors, "
        f"{counts['boundary']:,} other filesystems or mounts, "
        f"{counts['excluded']:,} excluded"
    )
    if counts["error"]:
        yield from ("", f"WARNING: {INCOMPLETE}")
    if not summary.allocation_reported:
        yield from ("", f"WARNING: {NO_ALLOCATION}")

    yield from _table(
        f"Directories below the root ({summary.project_count:,} in total)",
        "Path [newest file]",
        [
            (p.usage, f"{printable(p.path)} [{_date(p.newest_ns) or 'none'}]")
            for p in summary.projects
        ],
    )
    for title, items in (
        ("Largest directories, including their contents", summary.directories),
        ("Largest files", summary.files),
    ):
        yield from _table(title, "Path", [(i.usage, printable(i.path)) for i in items])
    for title, column, groups in (
        ("File types", "Type (files)", summary.types),
        ("Last modification", "Age at scan time (files)", summary.ages),
    ):
        rows = [(g.usage, f"{g.label} ({g.usage.files:,})") for g in groups]
        yield from _table(title, column, rows)
    owners = [(o.usage, f"{_clean(o.name or o.uid)} ({o.uid})") for o in summary.owners]
    yield from _table("Owners", "Owner", owners)
    if summary.omissions:
        yield from ("", "Not included")
        for o in summary.omissions:
            yield f"  {_clean(o.reason)} ({_clean(o.detail)}): {printable(o.path)}"
        hidden = sum(counts.values()) - len(summary.omissions)
        if hidden > 0:
            yield f"  ... and {hidden:,} more"


def findings_text(findings: Findings) -> str:
    """Format findings for a terminal."""
    return "\n".join(_findings_lines(findings))


def _findings_lines(findings: Findings) -> Iterator[str]:
    yield from _header(findings.metadata)
    yield from ("", *FINDINGS_NOTICE)
    yield (
        f"Items smaller than {human_size(findings.min_size)} are left out. "
        f"'Old' means {findings.older_than_days:,} days before the scan."
    )
    if findings.unreadable:
        yield from ("", f"WARNING: {INCOMPLETE}")
    if not findings.allocation_reported:
        yield from ("", f"WARNING: {NO_ALLOCATION}")
    if not findings.rules:
        yield from ("", "Nothing to review was found.")
    category = None
    for group in findings.rules:
        rule = group.rule
        if rule.category != category:
            category = rule.category
            yield from ("", f"=== {CATEGORIES[category]} ===")
        usage = group.usage
        size = human_size(
            usage.allocated_bytes
            if findings.allocation_reported
            else usage.apparent_bytes
        )
        title = f"{rule.title}: {group.count:,}, {size} ({rule.confidence} confidence)"
        yield from ("", title, f"  Why:   {rule.reason}", f"  Check: {rule.check}")
        rows = [
            (f.usage, f"{printable(f.path)} ({f.evidence})") for f in group.examples
        ]
        yield from _rows("Path (evidence)", rows)
        if group.count > len(rows):
            yield f"  ... and {group.count - len(rows):,} more"


def _table(title: str, column: str, rows: list[tuple[Usage, str]]) -> Iterator[str]:
    if rows:
        yield from ("", title)
        yield from _rows(column, rows)


def _rows(column: str, rows: list[tuple[Usage, str]]) -> Iterator[str]:
    yield f"{'Allocated':>12} {'Apparent':>12}  {column}"
    for usage, text in rows:
        allocated = human_size(usage.allocated_bytes)
        apparent = human_size(usage.apparent_bytes)
        yield f"{allocated:>12} {apparent:>12}  {text}"
