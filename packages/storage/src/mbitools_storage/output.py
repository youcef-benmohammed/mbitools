"""Present results as text, JSON or TSV.

File names are untrusted: they can contain control characters or invalid UTF-8.
"""

import base64
import json
from collections.abc import Iterator, Sequence
from datetime import UTC, datetime

from mbitools_storage.compare import Change, Comparison, size_change
from mbitools_storage.duplicates import Duplicates
from mbitools_storage.findings import CATEGORIES, Findings
from mbitools_storage.residency import Residency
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


def clean(value: object) -> str:
    """Escape a value from a snapshot, which may come from someone else."""
    try:
        return printable(str(value).encode("utf-8", "surrogateescape"))
    except UnicodeEncodeError:
        return printable(str(value).encode("utf-8", "backslashreplace"))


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


def date_text(time_ns: int | None) -> str | None:
    if time_ns is None:
        return None
    return datetime.fromtimestamp(time_ns / 10**9, UTC).date().isoformat()


def _json(kind: str, metadata: dict[str, object], content: dict[str, object]) -> str:
    header = {"format": f"mbitools-storage-{kind}", "format_version": 1}
    return json.dumps({**header, "scan": _json_scan(metadata), **content}, indent=2)


def _json_scan(metadata: dict[str, object]) -> dict[str, object]:
    path = _json_path(str(metadata["root"]).encode("utf-8", "surrogateescape"))
    root = {key.replace("path", "root"): value for key, value in path.items()}
    return {**metadata, **root}


def summary_json(summary: Summary) -> str:
    """Format a summary as versioned JSON."""
    content: dict[str, object] = {
        "allocation_reported": summary.allocation_reported,
        "total": {
            "directories": summary.directory_count,
            **_json_usage(summary.total),
        },
        "maybe_offline": _json_usage(summary.maybe_offline),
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
                "newest_file": date_text(p.newest_ns),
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
        ("maybe_offline", None, *_numbers(summary.maybe_offline), None),
        *(
            ("project", printable(p.path), *_numbers(p.usage), date_text(p.newest_ns))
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
            ("owner", o.uid, *_numbers(o.usage), clean(o.name or ""))
            for o in summary.owners
        ),
        *(
            (clean(o.reason), printable(o.path), *none, clean(o.detail))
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


FROM_LIST = (
    "This snapshot was made from a list, so items that the list left out are unknown."
)


def warnings(result: Summary | Findings) -> list[str]:
    """Return what limits the reliability of a result."""
    if isinstance(result, Summary):
        errors = result.omission_counts["error"]
    else:
        errors = result.unreadable
    found = [INCOMPLETE] if errors else []
    if result.metadata.get("source") == "list":
        found.append(FROM_LIST)
    if not result.allocation_reported:
        found.append(NO_ALLOCATION)
    return found


def summary_text(summary: Summary) -> str:
    """Format a summary for a terminal."""
    return "\n".join(_summary_lines(summary))


def _header(metadata: dict[str, object]) -> Iterator[str]:
    yield f"Root:         {clean(metadata.get('root'))}"
    yield f"Filesystem:   {clean(metadata.get('filesystem_type') or 'unknown')}"
    started, finished = metadata.get("started_at"), metadata.get("finished_at")
    if metadata.get("source") == "list":
        yield f"Listed:       {clean(started)}"
    else:
        yield f"Scanned:      {clean(started)} to {clean(finished)}"


def offline_text(summary: Summary) -> str:
    """Describe files whose contents may not be on disk."""
    usage = summary.maybe_offline
    size = human_size(usage.apparent_bytes)
    return (
        f"On disk?      {usage.files:,} files ({size} apparent) use no space here. "
        "They may be on tape or fully sparse"
    )


def _summary_lines(summary: Summary) -> Iterator[str]:
    total, counts = summary.total, summary.omission_counts
    yield from _header(summary.metadata)
    yield (
        f"Entries:      {total.files:,} files, {summary.directory_count:,} directories"
    )
    yield f"Allocated:    {human_size(total.allocated_bytes)}"
    yield f"Apparent:     {human_size(total.apparent_bytes)}"
    if summary.maybe_offline.files:
        yield offline_text(summary)
    yield (
        f"Not included: {counts['error']:,} errors, "
        f"{counts['boundary']:,} other filesystems or mounts, "
        f"{counts['excluded']:,} excluded"
    )
    for warning in warnings(summary):
        yield from ("", f"WARNING: {warning}")

    yield from _table(
        f"Directories below the root ({summary.project_count:,} in total)",
        "Path [newest file]",
        [
            (p.usage, f"{printable(p.path)} [{date_text(p.newest_ns) or 'none'}]")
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
    owners = [(o.usage, f"{clean(o.name or o.uid)} ({o.uid})") for o in summary.owners]
    yield from _table("Owners", "Owner", owners)
    if summary.omissions:
        yield from ("", "Not included")
        for o in summary.omissions:
            yield f"  {clean(o.reason)} ({clean(o.detail)}): {printable(o.path)}"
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
    for warning in warnings(findings):
        yield from ("", f"WARNING: {warning}")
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


READING_NOTICE = "Identical contents do not mean that a copy is unneeded."
OFFLINE_LIMITS = (
    "Offline files are recognised only by the space they use and, on Lustre, by their "
    "layout. Other systems can hide them."
)
RECALL_SUSPECTED = (
    "A file gained space while it was read, as if it was recalled from slower "
    "storage. No other partly stored file was read after it."
)


def duplicates_json(result: Duplicates) -> str:
    """Format confirmed duplicates as versioned JSON."""
    content: dict[str, object] = {
        "min_size_bytes": result.min_size,
        "not_read": {
            "maybe_offline": _json_usage(result.not_read["offline"]),
            "partly_stored": _json_usage(result.not_read["partial"]),
        },
        "recall_suspected": result.recall_suspected,
        "detection_limits": OFFLINE_LIMITS,
        "files_compared": result.files_compared,
        "bytes_read": result.bytes_read,
        "group_count": result.group_count,
        "extra_copies": _json_usage(result.extra),
        "groups": [
            {
                "sha256": g.sha256,
                "size_bytes": g.size,
                "extra_copies": _json_usage(g.extra),
                "files": [_json_path(path) for path in g.paths],
            }
            for g in result.groups
        ],
        "skipped_count": result.skipped_count,
        "skipped": [{**_json_path(s.path), "reason": s.reason} for s in result.skipped],
    }
    return _json("duplicates", result.metadata, content)


def duplicates_tsv(result: Duplicates) -> str:
    """Format as one row per file. Files in the same group are identical."""
    rows = [
        (number, g.sha256, g.size, printable(path))
        for number, g in enumerate(result.groups, 1)
        for path in g.paths
    ]
    return _tsv("group sha256 size_bytes path", rows)


def duplicates_text(result: Duplicates) -> str:
    """Format confirmed duplicates for a terminal."""
    return "\n".join(_duplicates_lines(result))


def _duplicates_lines(result: Duplicates) -> Iterator[str]:
    yield from _header(result.metadata)
    yield (
        f"Compared:     {result.files_compared:,} files of the same size, reading "
        f"{human_size(result.bytes_read)}"
    )
    yield (
        f"Duplicates:   {result.group_count:,} groups; extra copies use "
        f"{human_size(result.extra.allocated_bytes)} allocated, "
        f"{human_size(result.extra.apparent_bytes)} apparent"
    )
    reasons: tuple[tuple[Residency, str], ...] = (
        ("offline", "may be offline, for example on tape"),
        ("partial", "use less space than their size"),
    )
    for state, reason in reasons:
        usage = result.not_read[state]
        if usage.files:
            size = human_size(usage.apparent_bytes)
            yield f"Not read:     {usage.files:,} files ({size}) that {reason}"
    if result.recall_suspected:
        yield from ("", f"WARNING: {RECALL_SUSPECTED}")
    yield from ("", READING_NOTICE, OFFLINE_LIMITS)
    for g in result.groups:
        yield from ("", f"{len(g.paths)} files of {human_size(g.size)}")
        yield from (f"  {printable(path)}" for path in g.paths)
    if result.group_count > len(result.groups):
        yield f"... and {result.group_count - len(result.groups):,} more groups"
    if result.skipped_count:
        yield from ("", f"WARNING: {result.skipped_count:,} files were not compared")
        yield from (f"  {printable(s.path)}: {s.reason}" for s in result.skipped)


def _status(change: Change) -> str:
    if change.before is None:
        return "new"
    return "removed" if change.after is None else "changed"


def compare_json(result: Comparison) -> str:
    """Format a comparison as versioned JSON."""

    def usage(value: Usage | None) -> dict[str, int] | None:
        return None if value is None else _json_usage(value)

    content: dict[str, object] = {
        "after": _json_scan(result.after),
        "warnings": result.warnings,
        "depth": result.depth,
        "total": {
            "before": usage(result.total.before),
            "after": usage(result.total.after),
        },
        "changed_count": result.changed_count,
        "changes": [
            {
                **_json_path(c.path),
                "status": _status(c),
                "before": usage(c.before),
                "after": usage(c.after),
            }
            for c in result.changes
        ],
    }
    return _json("comparison", result.before, content)


def compare_tsv(result: Comparison) -> str:
    """Format a comparison as one row per directory."""
    rows = [
        (
            printable(c.path) or ".",
            _status(c),
            size_change(c),
            size_change(c, allocated=False),
            (c.after or Usage()).files - (c.before or Usage()).files,
        )
        for c in (result.total, *result.changes)
    ]
    header = "path status allocated_change apparent_change files_change"
    return _tsv(header, rows)


def compare_text(result: Comparison) -> str:
    """Format a comparison for a terminal."""
    return "\n".join(_compare_lines(result))


def _signed_size(size: int) -> str:
    return f"{'-' if size < 0 else '+'}{human_size(abs(size))}"


def _compare_lines(result: Comparison) -> Iterator[str]:
    for label, metadata in (("Before", result.before), ("After", result.after)):
        when = clean(metadata.get("started_at"))
        yield f"{label + ':':8}{clean(metadata.get('root'))}, {when}"
    for warning in result.warnings:
        yield from ("", f"WARNING: {warning}")
    yield from ("", f"{'Allocated':>12} {'Apparent':>12} {'Files':>12}  Directory")
    for c in (result.total, *result.changes):
        files = (c.after or Usage()).files - (c.before or Usage()).files
        name = printable(c.path) or "Total"
        status = "" if _status(c) == "changed" else f" ({_status(c)})"
        yield (
            f"{_signed_size(size_change(c)):>12} "
            f"{_signed_size(size_change(c, allocated=False)):>12} "
            f"{files:>+12,}  {name}{status}"
        )
    if result.changed_count > len(result.changes):
        hidden = result.changed_count - len(result.changes)
        yield f"... and {hidden:,} more changed directories"
