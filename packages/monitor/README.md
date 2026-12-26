# MBITools Monitor

One command shows how your Slurm jobs and workflows are doing, and why some of them
failed.

It reads what Slurm, Snakemake and Nextflow already record, explains the problems it
finds, and makes one interactive HTML page that works offline. It never submits,
changes or cancels anything.

> **Status: release candidate, not on PyPI yet.** Tested on a small Slurm 23.11
> installation with Snakemake 7, 8 and 9 and Nextflow 25.10, and
> with a short check on one production cluster ([details](https://github.com/youcef-benmohammed/mbitools/blob/main/docs/monitor/validation.md)).

## Install

You need Linux and Python 3.11 or later. Monitor has no other dependency. See
[Installation](https://github.com/youcef-benmohammed/mbitools/blob/main/docs/monitor/installation.md).

## Use

On a login node of your cluster, run:

```bash
mbi-monitor
```

It prints a summary and saves `~/mbi-monitor/dashboard.html`. Copy this file to your
computer, or open it where you are:

```text
Collected:  2026-12-25 14:09, jobs of the last 7 days
Jobs:       14 pending, 2 running, 36 completed, 15 failed
Workflows:  1 running, 3 completed, 4 failed
Problems:   12, and 2 suggestions
  Out of memory: rule align of rnaseq (3 times)
  Command not found: job 1203 (qc)
Dashboard:  /home/alice/mbi-monitor/dashboard.html
```

| Command | Shows |
|---|---|
| `mbi-monitor` | Everything, and makes the dashboard |
| `mbi-monitor --watch` | The same, repeated until you press Ctrl+C |
| `mbi-monitor jobs` | Your jobs, with requested and used resources |
| `mbi-monitor workflows` | Snakemake and Nextflow runs, with progress |
| `mbi-monitor diagnose` | Problems, their evidence, and what to do |
| `mbi-monitor diagnose 1203` | The same for one job |
| `mbi-monitor history` | What was seen earlier, and comparisons of two runs |

## Safety

- Monitor runs only `squeue`, `sacct`, `sinfo` and `scontrol show config`, and asks
  only for your own jobs.
- It writes only in its own directory, and it does not need administrator rights.
- It does not read the contents of your job logs. It only tells you where they are.
- Nothing is sent anywhere. The dashboard contains job names and paths, so check it
  before you share it.

[Security and privacy](https://github.com/youcef-benmohammed/mbitools/blob/main/docs/monitor/security.md) has the details.

## Documentation

[User guide](https://github.com/youcef-benmohammed/mbitools/blob/main/docs/monitor/user-guide.md) ·
[Commands](https://github.com/youcef-benmohammed/mbitools/blob/main/docs/monitor/cli.md) ·
[Findings](https://github.com/youcef-benmohammed/mbitools/blob/main/docs/monitor/findings.md) ·
[Slurm](https://github.com/youcef-benmohammed/mbitools/blob/main/docs/monitor/slurm.md) ·
[Snakemake and Nextflow](https://github.com/youcef-benmohammed/mbitools/blob/main/docs/monitor/workflows.md) ·
[Shared clusters](https://github.com/youcef-benmohammed/mbitools/blob/main/docs/monitor/hpc-deployment.md) ·
[Troubleshooting](https://github.com/youcef-benmohammed/mbitools/blob/main/docs/monitor/troubleshooting.md) ·
[Known limitations](https://github.com/youcef-benmohammed/mbitools/blob/main/docs/monitor/limitations.md)

## License

MIT
