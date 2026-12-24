# 0008: Four threads until shared storage is measured

## Status

Accepted, 2026-12-24.

## Context

On a fast local disk, one thread is about 7 times faster than four. With a simulated
delay for each request, as on shared storage, more threads are faster. Each thread
also adds load to metadata servers that everyone uses.

## Decision

- The default stays at four threads, which means at most four metadata requests at
  the same time. It is not tuned for local disks, the case that needs it least.
- `--threads` accepts 1 to 64, and `--max-rate` limits the total.
- The number is never adapted automatically: the load must be predictable.
- `duplicates` reads one file at a time.
- The default changes only with [measurements](../storage/performance.md) from real shared
  storage.

## Evidence added for 0.1.0

With 0.1 ms of delay for each file, four threads were the fastest setting. Without
delay they still read 50,000 entries per second, more than most administrators would
allow. More than four helped only with longer delays. So four is slow in no tested
case, while one thread is, and eight adds load for a gain that is not certain.
[Measurements](../storage/performance.md#threads).

## Consequences

- Local scans are slower than they could be, unless the user sets `--threads 1`.
