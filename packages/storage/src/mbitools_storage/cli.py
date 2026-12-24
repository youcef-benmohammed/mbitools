"""Command-line entry point."""

import argparse
from collections.abc import Sequence

from mbitools_storage import __version__


def main(argv: Sequence[str] | None = None) -> int:
    """Run the command line and return its exit status."""
    parser = argparse.ArgumentParser(
        prog="mbi-storage",
        description="Read-only analysis of scientific and HPC storage.",
        epilog="No analysis command is available yet.",
    )
    parser.add_argument(
        "--version", action="version", version=f"%(prog)s {__version__}"
    )
    parser.parse_args(argv)
    parser.print_help()
    return 0
