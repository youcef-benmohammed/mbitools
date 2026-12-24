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

The default of four threads is a compromise that is supported by the measurements
below, not the best number for every system.

## Measurements

All on one virtual computer with 4 CPU cores and a local disk.

### Threads

Entries read per second, from 4,101 entries in memory, with a delay added for each
file to imitate shared storage:

| Delay per file | 1 thread | 2 | **4** | 8 | 16 |
|---|---|---|---|---|---|
| None | **165,000** | 47,000 | 51,000 | 28,000 | 48,000 |
| 0.1 ms | 5,800 | 10,700 | **19,500** | 16,300 | 14,100 |
| 0.5 ms | 1,600 | 3,200 | 6,200 | 11,400 | **14,400** |
| 2 ms | 480 | 950 | 1,900 | 3,600 | **6,600** |

- On a local disk, use `--threads 1`. Python runs one thread at a time, and switching
  between them costs more than it saves. With 610,000 entries on disk, one thread
  needed 5 s and four needed 40 s.
- With slow answers, more threads are faster, but each one adds load for everybody.

**No speed was measured on a real Lustre, GPFS or NFS service.** Lustre and NFS were
[tested for correct results](validation.md#results) in an emulated computer, whose
speed means nothing.

### Memory

| Command | 2,000,000 entries | |
|---|---|---|
| `import` | 17 s | 126 MB |
| `summary` | 15 s | 122 MB |
| `findings`, no copies found | 14 s | 34 MB |
| `findings`, every file has the name and size of another | 25 s | 926 MB |
| `report` | 25 s | 123 MB |
| `compare` | 3 s | 44 MB |

`summary`, `findings` and `report` ran at the same time. The snapshot used 118 MB. The
memory for `findings` depends mostly on the number of files that share a name and size
with another: allow 0.5 GB for each million. A larger `--min-size` reduces it.

### Reading for duplicates

Two files of 1 GB were compared in 2.1 s with 33 MB of memory, from a local disk.

### Interrupted scans

A scan cannot be resumed. A tree changes in the meantime, and joining two halves would
give totals that were never true. Scan large trees project by project instead.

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
