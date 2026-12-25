# Validation on real filesystems

`packages/storage/validation/validate.py` checks Storage on a filesystem with
synthetic files, and prints a JSON document without paths, computer names or user
names. Use it before you rely on Storage on a new system.

## Results

Done on 2026-12-24, in virtual machines unless the table says otherwise, and never with
research data.

| Filesystem | Basic checks | Offline files |
|---|---|---|
| ext4, XFS, btrfs, btrfs with zstd, tmpfs, overlay, FUSE | 10 of 10 | |
| NFS 3, NFS 4.2 (Linux 6.8 server) | 10 of 10 for each | Not possible here |
| NFS 4 on a Slurm cluster, in a batch job (Linux 6.1 client), run and reported by a user | 10 of 10 | Not done |
| Lustre 2.17.90 (one MDT, two OSTs, ldiskfs) | 10 of 10 | 4 of 4 |
| **GPFS/Spectrum Scale** | **Not done**: it is proprietary | **Not done** |

Slurm 23.11 on one node: a scan as a batch job, two scans at the same time, a job
cancelled while it was running and jobs stopped by their time limit all behaved as
described in the [deployment guide](hpc-deployment.md).

What this does **not** show:

- Behaviour with large trees or under heavy load on a production system: the cluster
  check used about 500 synthetic files
- A real tape library, or HSM products other than Lustre's own with its POSIX copytool
- Speed on shared storage
- Anything about GPFS

## Everything in one Slurm job

`cluster_test.py` runs the basic checks and a small speed measurement. With
`--project`, it also scans real data. Use the Python that has Storage, and give a
directory on the storage to test:

```bash
~/mbi-storage/bin/python packages/storage/validation/cluster_test.py submit \
  /shared/scratch/$USER --project /shared/scratch/$USER/project
```

It first creates 30,000 small files (about 125 MB), then submits one job. If your
cluster needs an account or a partition, set `SBATCH_ACCOUNT` or `SBATCH_PARTITION`
before.

- **The project is only read**: names, sizes and dates, never file contents. The scan
  uses two threads and at most 500 requests per second. `du` then counts the project
  again, without such a limit.
- The project's scan stops after 120 minutes, and so does `du`. Change this with
  `--minutes`.
- `duplicates` is used on synthetic files only.

When `job.log` ends with `FINISHED`, share `results.json` from the results directory,
by default `~/mbi-cluster-test`. It contains no paths, computer names or user names,
but it does contain the project's size and number of files. **Do not share the other
files**: they contain paths.

Results other than `pass`: `stopped` means that the time limit was reached. `DIFFERS`
means that the scan and `du` disagree by more than 1%, which is normal only if the
project was changing. Nothing is deleted: the script prints how to remove its files.

## Basic checks

They take about a minute and use 25 MB. Run them as an ordinary user, in a job if your
site prefers. Give a directory that does not exist yet:

```bash
python validate.py basic /shared/scratch/$USER/mbi-validation > basic.json
```

They check totals against `du` and GNU find, hard links, duplicates, unreadable
directories, four scans at once, a terminated scan, and that nothing in the tree has
changed. **Expected result:** every line starts with `pass`, and the command ends with
status 0. Remove the directory and the `.sqlite` file next to it afterwards.

## Offline files

Do this with an administrator who can release files, and tell them first. If detection
fails, two small files are recalled.

1. Create two identical files, alone in a new directory:

   ```bash
   mkdir offline && dd if=/dev/urandom of=offline/a bs=1M count=10 && cp offline/a offline/b
   ```

2. Move them to tape. On Lustre:

   ```bash
   lfs hsm_archive offline/a offline/b
   ```

   When `lfs hsm_state offline/a` shows `archived`:

   ```bash
   lfs hsm_release offline/a offline/b
   ```

   On GPFS/Spectrum Scale, an administrator migrates them with your HSM software.

3. Run the checks. On Lustre:

   ```bash
   python validate.py offline offline/a offline/b --state-command "lfs hsm_state" > offline.json
   ```

   On GPFS/Spectrum Scale, use `--state-command "mmlsattr -L"`.

**Expected result:** the first three checks pass, and the fourth is skipped. With
`--recall`, the fourth reads both files, so they come back from tape and must be
reported as duplicates.

**If a line shows `RECALLED`, stop.** Do not use `duplicates` on that system, and
report the output, which includes the number of blocks of the released files.

Repeat with files that keep a stub or are partly recalled, if your system has them.

## Performance

Run the [benchmark](performance.md#benchmark-your-storage), and ask your administrators
about the load during it.

## Report

[Open an issue](https://github.com/youcef-benmohammed/mbitools/issues) with the JSON,
the version of the filesystem, and whether data can be on tape. Failures are as useful
as passes.
