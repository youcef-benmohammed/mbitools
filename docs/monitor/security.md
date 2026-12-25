# Security and privacy of Monitor

## What it runs

Only `squeue`, `sacct`, `sinfo` and `scontrol show config`. The code refuses every other
command. They run directly, not through a shell. Monitor cannot submit, change, cancel or
requeue a job.

## What it reads

- The answers of these commands, for your own jobs only. Jobs of other users are dropped
  if Slurm sends them anyway.
- Workflow logs that belong to you. Files of other users are left out, also if they are
  readable.
- The names and directories of your own processes, to recognise running workflows.

It does not read the contents of job logs, inputs or results. It checks whether a job's
log exists, and shows its path.

## What it writes

Only `~/mbi-monitor`, or the places that you name. The directory and its files can be read
only by you. It never replaces a file that it did not make.

## What it leaves out

Commands can contain passwords. Monitor does not save or show:

- the `sbatch` line of a job, which it reads only to find the log path;
- the command line of Snakemake or Nextflow, except the name of the pipeline;
- the shell commands of rules, and environment variables.

It does save job names, rule names, wildcards, error messages of workflow engines, paths,
node names, your account and your user name. These can still be sensitive, for example if
a sample name is part of a job name. Check the dashboard and exported files before you
share them.

## The dashboard

It is one file without external parts. Its security policy blocks every connection and
every script except its own. Names from Slurm are always shown as text, so a job name
cannot run code.

Monitor sends nothing anywhere, and does not look for updates.

Report a problem as described in the [security policy](../../SECURITY.md).
