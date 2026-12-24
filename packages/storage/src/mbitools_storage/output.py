"""Present a summary as text, JSON or TSV.

File names are untrusted: they can contain control characters or invalid UTF-8.
"""

import base64
import json
from collections.abc import Iterator

from mbitools_storage.summary import Summary, Usage

JSON_FORMAT = "mbitools-storage-summary"
JSON_FORMAT_VERSION = 1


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


def to_json(summary: Summary) -> str:
    """Format as versioned JSON."""
    document = {
        "format": JSON_FORMAT,
        "format_version": JSON_FORMAT_VERSION,
        "scan": summary.metadata,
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
        "owners": [
            {"uid": o.uid, "name": o.name, **_json_usage(o.usage)}
            for o in summary.owners
        ],
    }
    return json.dumps(document, indent=2)


def to_tsv(summary: Summary) -> str:
    """Format as one table. Paths use the same escaping as text output."""
    rows: list[tuple[str, str, Usage | None, str]] = [
        ("total", "", summary.total, ""),
        *(("directory", printable(d.path), d.usage, "") for d in summary.directories),
        *(("file", printable(f.path), f.usage, "") for f in summary.files),
        *(("owner", str(o.uid), o.usage, _clean(o.name or "")) for o in summary.owners),
        *(
            (o.reason, printable(o.path), None, _clean(o.detail))
            for o in summary.omissions
        ),
    ]
    lines = ["section\titem\tfiles\tapparent_bytes\tallocated_bytes\tdetail"]
    for section, item, usage, detail in rows:
        numbers = (
            (usage.files, usage.apparent_bytes, usage.allocated_bytes)
            if usage
            else ("", "", "")
        )
        lines.append("\t".join(map(str, (section, item, *numbers, detail))))
    return "\n".join(lines)


def to_text(summary: Summary) -> str:
    """Format for a terminal."""
    return "\n".join(_text_lines(summary))


def _text_lines(summary: Summary) -> Iterator[str]:
    scan, total = summary.metadata, summary.total
    counts = summary.omission_counts
    yield f"Root:         {_clean(scan.get('root'))}"
    yield f"Filesystem:   {_clean(scan.get('filesystem_type') or 'unknown')}"
    started, finished = scan.get("started_at"), scan.get("finished_at")
    yield f"Scanned:      {_clean(started)} to {_clean(finished)}"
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
        yield ""
        yield "WARNING: some items could not be read, so the totals are incomplete."
    if not summary.allocation_reported:
        yield ""
        yield "WARNING: this filesystem reported no allocated space for any file."
        yield "Items are ordered by apparent size instead."

    for title, items in (
        ("Largest directories, including their contents", summary.directories),
        ("Largest files", summary.files),
    ):
        if items:
            yield from ("", title, f"{'Allocated':>12} {'Apparent':>12}  Path")
            for item in items:
                yield f"{_sizes(item.usage)}  {printable(item.path)}"
    if summary.owners:
        yield from ("", "Owners", f"{'Allocated':>12} {'Apparent':>12}  Owner")
        for owner in summary.owners:
            name = _clean(owner.name or "unknown")
            yield f"{_sizes(owner.usage)}  {name} ({owner.uid})"
    if summary.omissions:
        yield from ("", "Not included")
        for omission in summary.omissions:
            path = printable(omission.path)
            yield f"  {omission.reason} ({_clean(omission.detail)}): {path}"
        hidden = sum(counts.values()) - len(summary.omissions)
        if hidden:
            yield f"  ... and {hidden:,} more"


def _sizes(usage: Usage) -> str:
    allocated = human_size(usage.allocated_bytes)
    apparent = human_size(usage.apparent_bytes)
    return f"{allocated:>12} {apparent:>12}"
