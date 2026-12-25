# Architecture of Monitor

Every collection makes one snapshot, and all results come from it. Collecting, judging
and showing are separate, so each can be tested without a cluster.

```text
Slurm commands ─ commands.py ─ slurm.py ──────────┐
workflow files ─ files.py ─┬ snakemake.py ┐       ├─ collect.py ─ Snapshot ─┬─ metrics.py
                           └ nextflow.py ─┴ discovery.py                    ├─ analysis.py
                              history.py (SQLite) ──┘ <── saved ────────────┤
                                                                            └─ report.py, output.py
```

| Module | Role |
|---|---|
| `model.py` | Jobs, tasks, runs and snapshots. `None` always means "not known" |
| `commands.py` | The only place that starts programs, with a list of allowed ones |
| `slurm.py` | Reads and combines the answers of Slurm |
| `files.py` | Opens only regular files of the current user |
| `snakemake.py`, `nextflow.py` | Read the runs of one engine |
| `discovery.py` | Finds launch directories, and links steps to jobs |
| `collect.py` | Combines all sources, and keeps going if one fails |
| `metrics.py` | Efficiency values, or the reason why there is none |
| `analysis.py` | The rules behind [findings](findings.md) |
| `history.py` | The SQLite file |
| `report.py`, `dashboard.*` | The HTML page |
| `output.py`, `cli.py`, `config.py` | Text, CSV, commands and settings |

## Add a workflow engine

Write a module that returns `WorkflowRun` objects, and call it in `discovery.py`. Metrics,
findings, history and dashboard then work without changes.

## Add a job system

Write a collector that returns `Job` objects with Slurm's state names, and call it in
`collect.py`.

The reasons for the main choices are in
[decision 0009](../adr/0009-monitor-observes-and-never-acts.md).
