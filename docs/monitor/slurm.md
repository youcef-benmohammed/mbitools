# Slurm support

## What is asked

| Command | Used for | If it is missing |
|---|---|---|
| `squeue --user=YOU` | Waiting and running jobs, reasons, dependencies | Only finished jobs are known |
| `sacct --user=YOU` | Finished jobs, exit codes, measured usage | Only the queue is known, and no usage |
| `sinfo` | Partitions and their limits | No partition table |
| `scontrol show config` | Cluster name, and whether usage is measured | The cluster has no name |

One collection runs at most six of these commands, one after another. Each has a time
limit. If one fails, the others are still used, and the dashboard says what is missing.
If the controller does not answer in time, it is not asked again in that collection.

Monitor asks `sacct` which fields it offers, so older versions work with fewer details.
Your own settings, such as `SQUEUE_FORMAT`, do not change what Monitor reads.

## Where each value comes from

| Value | Kind | Source |
|---|---|---|
| CPUs, memory, GPUs, time limit | Requested | `ReqTRES`, or `ReqMem` and `ReqCPUS` |
| CPUs, memory, GPUs, nodes | Allocated | `AllocTRES` |
| CPU time | Measured, when the job ends | `TotalCPU` |
| Highest memory | Measured from time to time | `MaxRSS` of the job's steps |
| GPU use | Measured on few clusters | `TRESUsageInAve` with `gres/gpuutil` |
| Expected start | Slurm's estimate, which can change | `squeue` |

- **CPU efficiency** is the CPU time, divided by the run time and the allocated CPUs. It
  can be slightly above 100%.
- **Memory efficiency** is the highest memory, divided by the allocated memory. Slurm
  records the largest task only, so there is no value for steps with several tasks.
- Slurm can lose the CPU time of a job that was killed. If it records zero for a job that
  did not complete, Monitor shows no value.
- Slurm samples memory, by default every 30 seconds. Short peaks can be missed, and a
  short job may have no measurement.

## Special cases

- **Job arrays:** waiting tasks share one entry, and are counted one by one. Tasks that
  have started have their own entries.
- **Jobs that disappear:** if a job leaves the queue and Slurm keeps no result, its state
  is "unknown" and not "completed".
- **Logs:** Monitor shows a log only if the file exists. Their places come from Slurm, or
  from the default name `slurm-JOB.out`.

## Tested versions

Slurm 23.11.4, with accounting, on one computer that was controller and node, and Slurm
22.05.8 on a production cluster, with the [cluster check](validation.md). Older and
newer versions are supported by design, with fixtures for old memory formats and missing
fields, but they were not run. See [Validation](validation.md).
