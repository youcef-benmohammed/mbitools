# Monitor on a shared cluster

Monitor needs no administrator rights, no service and no open port. Each person installs
and runs it for themselves.

## Load on the cluster

- One collection runs at most six Slurm commands, one after another. This is about the
  same as looking at your queue and history by hand.
- `--watch` waits at least 30 seconds between two collections, and 120 by default. For a
  long workflow, 600 is enough:

  ```bash
  mbi-monitor --watch 600
  ```

- The history of many days can be large. Keep `--days` small if `sacct` is slow.
- Monitor looks at up to 500 directories by name, and reads only the logs of workflows.
  It does not walk through directories.

Ask your administrators before you run it all the time, or for many people.

## In a job

Login nodes often stop programs that run for a long time. `--watch` also works in a job,
if compute nodes may use the Slurm commands:

```bash
#!/bin/bash
#SBATCH --job-name=monitor
#SBATCH --time=1-00:00:00
#SBATCH --cpus-per-task=1
#SBATCH --mem=1G
~/mbi-monitor-env/bin/mbi-monitor --watch 600
```

At the end of its time, Slurm stops it. The dashboard and the history stay complete.

## See the dashboard

The page is one file. Copy it to your computer, or open it in the file browser of your
cluster's web portal. Some portals block JavaScript in files, and then the page says so.

## For administrators

- Monitor asks only for the jobs of the user who runs it, also if that person could see
  more.
- It can be installed once in a shared environment. Each user still has a private
  directory, `~/mbi-monitor`, that only they can read.
- [Security and privacy](security.md) lists every program, file and right that it uses.
