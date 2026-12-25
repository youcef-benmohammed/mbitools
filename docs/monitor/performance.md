# Performance of Monitor

Measured in a virtual machine with 4 CPUs and a local disk. Slurm's commands were
replaced by scripts that print ready answers, so the time that a real Slurm needs is not
included.

| Finished jobs | Time | Memory | Dashboard | History |
|---:|---:|---:|---:|---:|
| 5,000 | 0.6 s | 63 MiB | 4 MB | 9 MB |
| 50,000 | 4.8 s | 307 MiB | 16 MB | 93 MB |

The dashboard lists the 20,000 most recent jobs, and counts all of them. In Chromium,
this page opened in 0.3 s, and a search took 0.1 s.

On a real cluster, most of the time is spent waiting for `sacct`. Ask for fewer days if
it is slow, for example `--days 1`.

With `--watch`, workflow logs are read again only if they have changed.
