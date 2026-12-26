# Snakemake and Nextflow

Monitor reads the files that these programs write anyway. It does not change your
workflow, and you do not need to add options.

## Where Monitor looks

- the directories given with `--workflows` or in the [configuration](configuration.md);
- the current directory;
- the directories of your recent Slurm jobs, and up to six levels above them;
- the directories of your Snakemake and Nextflow processes on this computer;
- the directories where it saw a workflow before.

It checks at most 500 directories, and never searches a whole filesystem. It reads only
files that belong to you, up to 200 MiB each.

## Status of a run

| Status | Evidence |
|---|---|
| completed, failed, cancelled | The log or the history says so |
| running | Its process runs on this computer, its Slurm jobs are in the queue, or its log changed in the last 10 minutes |
| unknown | The log has no ending, and nothing shows that it still runs. It was probably interrupted |

## Snakemake

Monitor reads `.snakemake/log/*.snakemake.log` in the working directory.

| Version | Tested with |
|---|---|
| 7.32.4 | `--cluster sbatch`, with failures |
| 8.30.0 | The Slurm executor plugin, with failures and retries |
| 9.27.2 | The Slurm executor plugin and local jobs, with failures, a killed run and a run with nothing to do |

It shows rules, wildcards, progress, declared resources, attempts, times, failed rules
and their logs. From version 8, all Slurm jobs of a run have the same unreadable name.
Monitor replaces it with the name of the rule, from the log of the run or from the path of
the job's log.

Limits:

- Only the 10 most recent runs of each directory are read. The Reports section says how
  many were left out, and `runs` in the [configuration](configuration.md) raises this.
- Snakemake notices the end of a job with a delay, so a rule can be shown as running for
  a short time after its job has ended.
- For jobs that are not in Slurm's history, times include the wait in the queue.
- Group jobs are not split into their rules.
- `--quiet` can remove the lines that Monitor needs.
- A run whose log was deleted or is elsewhere is not found.

## Nextflow

Support for Nextflow is more basic. Monitor reads `.nextflow/history` and
`.nextflow.log` in the launch directory. It was tested with version 25.10.2, with the
Slurm and local executors, a failure and `-resume`.

It shows processes, tags, cached, finished and failed tasks, run times, and the paths of
`.command.log` and `.command.err` for failures.

Limits:

- The total number of tasks is not known, because Nextflow decides it during the run.
- Tasks are known only while their log exists. Nextflow keeps the last few logs as
  `.nextflow.log.1` and so on. The status of older runs is still known.
- A log in another place (`-log`) is not found.
- Nextflow's trace files are not read. Memory and CPU use come from Slurm.
- With `-resume`, cached tasks have no time.
