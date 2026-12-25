# Contributing

## Setup

You need Linux, Git and [uv](https://docs.astral.sh/uv/). From the repository root:

```bash
uv sync --all-packages
```

Without uv, use Python 3.11 or later and pip 25.1 or later in a virtual environment:

```bash
python -m pip install --group dev -e packages/storage -e packages/monitor
```

## Checks

CI runs these commands, and they must pass:

```bash
uv run ruff check .
uv run ruff format --check .
uv run mypy
uv run pytest
```

## Conventions

- Work on short-lived branches and open a pull request to `main`.
- Use [Conventional Commits](https://www.conventionalcommits.org/), with the
  application as scope, for example `feat(storage): add directory summary`.
- Add type hints and tests with every change.
- Record user-visible changes in the application's `CHANGELOG.md`.
- Record decisions that are costly to reverse in [`docs/adr`](docs/adr/README.md).
- Applications must not import each other.
- Never commit real paths, user names, sample identifiers or research data. Use
  synthetic examples.

## Read-only rules

Storage must not modify scanned data. Ruff blocks common destructive functions
such as `os.remove` and `shutil.rmtree` in application code. It cannot detect
every case, such as `Path.unlink()`, so reviewers must check for them too.

Monitor must not act on jobs or workflows. Only `commands.py` may start programs, and
only the queries in its list. Command lines, which can hold passwords, must never be
saved or shown.
