# Configuration of Monitor

Nothing needs to be configured. To change a default, create
`~/mbi-monitor/config.toml`. Every setting is optional:

```toml
days = 14                               # Job history to ask Slurm for (7)
keep_days = 180                         # How long the history is kept (90)
timeout = 30                            # Seconds for each Slurm command (60)
runs = 20                               # Runs to read in each directory (10)
workflows = ["/scratch/alice/rnaseq"]   # Launch directories to check always

[thresholds]
pending_hours = 48          # A waiting job is reported after this time (24)
cpu_efficiency = 0.5        # Report jobs below this share (0.5)
memory_efficiency = 0.3     # Report jobs below this share (0.3)
unused_memory_gib = 4       # ... that also leave this much unused (4)
min_minutes = 10            # Shorter jobs are not judged (10)
time_efficiency = 0.1       # Report jobs that use less of their limit (0.1)
near_limit = 0.9            # Report running jobs above this share (0.9)
gpu_percent = 20            # Report GPU use below this (20)
repeated_failures = 3       # Failures of the same work (3)
unusual_factor = 3          # Times the median duration (3)
bottleneck_share = 0.5      # Share of a workflow's time (0.5)
```

The values in brackets are the defaults. Options on the command line win. A wrong or
unknown setting stops Monitor with a message, so that a typing mistake is not ignored.
