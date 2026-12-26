# Troubleshooting Monitor

**"no job system or workflow was found here"**
Slurm's commands are not available on this computer. Run Monitor on a login node. If they
need a module, load it first.

**Exit status 3, or "This page is incomplete"**
A source could not be read, and the note names it. The rest is still correct. If `sacct`
gave no answer in time, use fewer days or more time:

```bash
mbi-monitor --days 1 --timeout 180
```

**CPU and memory use is not available**
Slurm records them when a job ends, so running jobs have none. If finished jobs have none
either, your cluster does not measure or keep them. Only the administrators can change
this. The Reports section lists what is available.

**A finished job has no memory value**
It probably ended before Slurm's first measurement.

**My workflow is missing**
Name the directory where you started it, with `--workflows`. It must contain
`.snakemake/log` or `.nextflow/history`. Runs older than `--days` are not shown.

**My workflow is "unknown" but it is running**
Monitor sees processes only on its own computer. If the engine runs on another login node
and has no job in the queue, nothing proves that it is alive.

**Jobs have names such as 1cd792c5-8a62-47c1-984d-1429fe8bdc7a**
Snakemake 8 and later give all jobs of a run such a name. Monitor finds the rule in the
log of the run, or in the path of the job's log, `.snakemake/slurm_logs/rule_NAME/`. If
the run was not read and the logs are in another place (`--slurm-logdir`), the name stays.

**The dashboard is empty, or says that it needs JavaScript**
Some mail programs and web portals block JavaScript. Save the file, and open it in a
browser.

**"was made by another version or program"**
The file `history.sqlite` is not a history that this version can read. Move it away, or use
another `--directory`.

**"history.sqlite: database is locked"**
Another Monitor is saving, or the filesystem does not support locks. Stop the other one,
or use `--directory` on another filesystem.
