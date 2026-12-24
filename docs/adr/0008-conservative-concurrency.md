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
- The default changes only with [measurements](../performance.md) from real shared
  storage.

## Consequences

- Local scans are slower than they could be, unless the user sets `--threads 1`.
