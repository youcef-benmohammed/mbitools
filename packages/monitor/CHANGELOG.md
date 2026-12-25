# Changelog

This project follows [Semantic Versioning](https://semver.org/).

## 0.1.0rc1

First release candidate. Not published.

### Added

- `mbi-monitor` collects the current user's Slurm jobs, Snakemake runs and Nextflow
  runs, and makes an offline HTML dashboard.
- `scan`, `report`, `jobs`, `workflows`, `diagnose` and `history`, with JSON output,
  and CSV for the lists.
- CPU, memory, time and GPU efficiency, each with its value or the reason why it is
  missing.
- Findings about failures, waiting jobs, unused resources and slow stages, with
  evidence, confidence and a suggested action.
- A history with changes of state and comparisons of two workflow runs.
- `--watch`, which repeats the collection until it is stopped, also if Slurm restarts.
