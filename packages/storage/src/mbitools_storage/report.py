"""Create a self-contained HTML report without scripts or external resources."""

from jinja2 import Environment, PackageLoader, StrictUndefined

from mbitools_storage import __version__
from mbitools_storage.findings import CATEGORIES, Findings
from mbitools_storage.output import (
    FINDINGS_NOTICE,
    clean,
    date_text,
    human_size,
    offline_text,
    printable,
    warnings,
)
from mbitools_storage.summary import Summary
from mbitools_storage.view import Usage


def to_html(root: bytes, summary: Summary, findings: Findings) -> str:
    """Format a summary and its findings as one HTML page."""
    prefix = root.rstrip(b"/") + b"/"

    def relative(path: bytes) -> str:
        return "." if path == root else printable(path.removeprefix(prefix))

    def rank(usage: Usage) -> int:
        if summary.allocation_reported:
            return usage.allocated_bytes
        return usage.apparent_bytes

    total = rank(summary.total)

    def percent(usage: Usage) -> float:
        return min(100.0, 100 * rank(usage) / total) if total else 0.0

    def shown(listed: int, count: int) -> str:
        return (
            f"The first {listed:,} of {count:,} are listed." if count > listed else ""
        )

    # File names are untrusted, so everything is escaped automatically.
    environment = Environment(
        loader=PackageLoader("mbitools_storage", ""),
        autoescape=True,
        undefined=StrictUndefined,
        trim_blocks=True,
        lstrip_blocks=True,
    )
    environment.filters.update(size=human_size, relative=relative, clean=clean)
    metadata = summary.metadata
    return environment.get_template("report.html.j2").render(
        root=printable(root),
        filesystem=clean(metadata.get("filesystem_type") or "unknown"),
        started=clean(metadata.get("started_at") or "an unknown date"),
        version=__version__,
        scan_version=clean(metadata.get("tool_version")),
        warnings=warnings(summary),
        notice=" ".join(FINDINGS_NOTICE),
        offline=offline_text(summary) if summary.maybe_offline.files else "",
        categories=CATEGORIES,
        summary=summary,
        findings=findings,
        rank=rank,
        width=lambda usage: f"{percent(usage):.1f}",
        share=lambda usage: f"{percent(usage):.1f}%",
        shown=shown,
        projects=[
            (f"{relative(p.path)} [{date_text(p.newest_ns) or 'none'}]", p.usage)
            for p in summary.projects
        ],
        types=[(t.label, t.usage) for t in summary.types],
        ages=[(a.label, a.usage) for a in summary.ages],
        owners=[(clean(o.name or o.uid), o.usage) for o in summary.owners],
        directories=[(relative(d.path), d.usage) for d in summary.directories],
        files=[(relative(f.path), f.usage) for f in summary.files],
    )
