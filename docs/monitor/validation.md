# Validation of Monitor

## Tested

| What | How |
|---|---|
| Slurm 23.11.4 | A real installation with accounting and memory limits, on one computer. Completed, failed, cancelled, held, blocked and array jobs, lack of memory and time limits |
| Slurm 22.05.8 | The cluster check below, on a production cluster with 1,554 jobs in 7 days. Every check passed |
| Snakemake 7.32.4, 8.30.0 and 9.27.2 | Real runs on this Slurm: success, failure, retries, a killed run, and during a run |
| Nextflow 25.10.2 | Real runs on this Slurm and locally: success, failure, `-resume`, and during a run |
| Other users | A second user on this Slurm did not see the first one's jobs |
| Missing, refused, slow and failing commands | Automatic tests with replaced commands |
| Old formats, damaged output, large histories | Automatic tests with invented data |
| Dashboard | Chromium, in light and dark mode, on wide and narrow screens |
| Python 3.11 to 3.14 | Automatic tests |

The automatic tests use output that was recorded from these installations, so they show
that Monitor reads this output correctly. They do not show how it behaves on another
cluster.

## Not tested yet

- Other production clusters, with their own limits, plugins and Slurm versions
- Jobs on several nodes, GPUs, and steps with several tasks on several nodes
- Home directories on NFS, GPFS or Lustre
- Tens of thousands of real jobs, and a slow accounting database
- Firefox and Safari

## Check your cluster

This script submits seven jobs of one CPU that end within minutes, waits for them, and
compares what Monitor says with what should have happened. Run it from the repository, in
the environment where Monitor is installed:

```bash
~/mbi-monitor-env/bin/python packages/monitor/validation/cluster_test.py
```

If your cluster needs them, add `--partition NAME` and `--account NAME`. The result is in
`~/mbi-monitor-test/results.json`. It holds states, versions and times, and no names or
paths, so you can share it. Delete `~/mbi-monitor-test` afterwards.
