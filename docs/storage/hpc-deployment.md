# HPC deployment

For users who run Storage on a cluster, and for administrators who offer it.

## Before the first scan

1. **Read [the HSM safety guide](hsm-safety.md)** if any data may be on tape.
   Scanning is safe, but `duplicates` reads files.
2. **Tell your administrators** before scanning millions of files. A scan asks the
   metadata servers about every file, and everyone shares them.
3. **Use a job**, not a login node.
4. **Start with one project** and a limit, such as `--threads 2 --max-rate 500`. Then
   [measure](performance.md) before going faster.

## Scan with Slurm

Save as `scan.sh`, and adapt the first lines to your cluster:

```bash
#!/bin/bash
#SBATCH --job-name=storage-scan
#SBATCH --cpus-per-task=1
#SBATCH --mem=2G
#SBATCH --time=04:00:00
#SBATCH --output=%x-%j.log
set -euo pipefail

root=$1
output=$2/$(basename "$root")-$(date +%F).sqlite

mbi-storage scan "$root" -o "$output" --max-rate 1000
mbi-storage report "$output" -o "${output%.sqlite}.html"
```

```bash
sbatch scan.sh /data/rnaseq "$HOME/storage-reports"
```

- One CPU is enough: a scan mostly waits, and Python uses one core at a time.
- In a log file, progress is written once a minute.
- With `set -e`, the report is skipped if some items could not be read (status 3). To
  make it anyway, end the scan line with `|| [ $? -eq 3 ]`.

**Cancelled jobs and time limits.** Slurm sends SIGTERM first. Storage then stops,
writes `the snapshot is incomplete` and ends with status 143. If the job is killed
without warning, there is no message. In both cases, every command refuses the
snapshot. A scan cannot be resumed: remove the file and scan again.

**How long?** At `--max-rate 1000`, a million entries take about 17 minutes. Ask for
more time than that, because the storage itself may be slower.

## Several projects

Scan them one after another. A job array that scans many projects at once multiplies
the load, because `--max-rate` limits only one scan. To limit an array, use `%1`:

```bash
sbatch --array=1-20%1 scan-array.sh
```

## Regular scans

```bash
scrontab -e
```

Then add, for example, `0 2 * * 0 /path/to/scan.sh /data/rnaseq /path/to/reports`.
Not every cluster allows `scrontab`. Compare the results with
`mbi-storage compare`.

## Without a scan

An administrator can often list files faster, or on a server. Storage reads the output
of GNU find:

```bash
find /data/rnaseq -xdev -printf '%y %s %b %T@ %U %G %D %i %n %u %p\0' > rnaseq.list
```

```bash
mbi-storage import rnaseq.list -o rnaseq.sqlite
```

Use an absolute path. `import` cannot know what `find` was unable to read, so check its
error messages. The list contains every path and user name.

## Where to put snapshots

- Outside the scanned directory. Another filesystem mounted below it is accepted.
- They need about 60 bytes for each file, plus the length of its name.
- Many metadata-heavy operations are avoided: a snapshot is one file, written in
  sequence and without locks, so home and scratch directories both work.
- Only you can read them by default (mode 600), because they contain paths and names.

## Permissions

Run Storage as an ordinary user. It records what that user can see and counts the rest
as errors. An administrator who scans as root sees everything, and so does anyone who
gets the snapshot. Use `--anonymous` for results that leave the group.

## Memory

About 170 MB for 600,000 entries when creating findings or a report. A scan itself
uses little memory. [Measurements](performance.md#memory).

## Install for everyone

See [Installation](installation.md#for-everyone-on-a-cluster).
