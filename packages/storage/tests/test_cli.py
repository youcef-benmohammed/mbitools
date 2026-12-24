import subprocess
import sys
from importlib.metadata import version

import pytest

from mbitools_storage import __version__
from mbitools_storage.cli import main


def test_version_matches_installed_metadata(
    capsys: pytest.CaptureFixture[str],
) -> None:
    with pytest.raises(SystemExit) as exit_info:
        main(["--version"])
    assert exit_info.value.code == 0
    assert capsys.readouterr().out == f"mbi-storage {version('mbitools-storage')}\n"
    assert version("mbitools-storage") == __version__


def test_without_arguments_prints_help(capsys: pytest.CaptureFixture[str]) -> None:
    assert main([]) == 0
    assert "No analysis command is available yet." in capsys.readouterr().out


def test_unknown_argument_is_a_usage_error() -> None:
    with pytest.raises(SystemExit) as exit_info:
        main(["--delete"])
    assert exit_info.value.code == 2


def test_runs_as_a_module() -> None:
    result = subprocess.run(
        [sys.executable, "-m", "mbitools_storage", "--version"],
        capture_output=True,
        check=True,
        text=True,
    )
    assert result.stdout == f"mbi-storage {__version__}\n"
