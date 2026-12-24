# Performance on shared storage

A scan sends one metadata request for each file and directory. On shared storage the
wait for each answer usually limits the speed, and the requests also slow down other
users. **A faster setting is not always an acceptable one.**

## Settings

| Setting | Effect |
|---|---|
| `scan --threads N` | At most N requests at the same time. Default: 4, maximum: 64 |
| `scan --max-rate N` | At most N requests per second, for all threads together |
| `duplicates --max-read-rate SIZE` | At most this many bytes read per second. It always reads one file at a time |
| `import` | No scan at all, if administrators provide a list |

There is no best number that suits every system. Known measurements, all on one
computer with 4 CPU cores and a local disk (610,000 entries, 130,000 directories):

| Threads | Time |
|---|---|
| 1 | 5 s |
| 4 | 40 s |

**No measurement on Lustre, GPFS or NFS exists yet.** With a simulated delay of 2 ms for
each directory, 4 threads needed 1.5 s and 16 threads 0.8 s for the same small tree.

## Benchmark your storage

Ask your administrators first. With the default options, the benchmark creates 12 trees
with 120,000 files in total, which use about 500 MB.

1. Install Storage and get `packages/storage/benchmarks/scan_threads.py` from the
   repository, both at the same version.
2. Create the trees on one computer, for example a login node:

   ```bash
   python scan_threads.py create /shared/scratch/mbi-benchmark
   ```

3. Run the benchmark on **another** computer that has not read them:

   ```bash
   sbatch --cpus-per-task=4 --mem=2G --exclusive --wrap \
     "python scan_threads.py run /shared/scratch/mbi-benchmark > benchmark.json"
   ```

4. Remove the directory when you have finished. The script never deletes it.

Why it is done this way:

- Every measurement scans a tree that this computer has never read, because metadata
  left in its cache would make a scan look much faster. The benchmark warns if the
  trees were made on the same computer.
- Each number of threads is used once per round, in random order, so that changes in
  the load affect all of them. `--seed` makes the order repeatable.
- The result includes every time, not only the median. If the times for one setting
  differ by more than about 20%, the storage was too busy: repeat it at another time.
- The trees can be used once per computer. To run more, use another node, or create
  more trees and skip the used ones with `--first-tree`.

The caches of the metadata servers cannot be emptied by users, so results describe
recently created files. Old data can be slower.

## Choose a setting

1. Find the smallest number of threads that reaches about 80% of the best speed.
2. Ask your administrators whether the request rate at that setting is acceptable, or
   limit it with `--max-rate`.
3. Record the filesystem, client version, number of threads and date with the result.

Notes for each filesystem, from their design and not from tests with Storage:

- **Lustre**: the size of a file can need requests to the object storage servers as
  well as the metadata server, so wide striping can make scans slower. An
  administrator can create a list on the server side.
- **GPFS/Spectrum Scale**: the first scan of a directory by a node also acquires locks.
  The policy engine is usually much faster for whole filesystems, but its output
  cannot be imported yet.
- **NFS**: one server usually answers everything. Start with one or two threads. The
  mount options `actimeo` and `noac` change the results, so record them.

## Send your results

The JSON contains no paths, computer names or user names. Check it, then open an issue
with it and the name and version of your filesystem.
