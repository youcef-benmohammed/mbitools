# History of Monitor

Slurm forgets jobs from its queue within minutes, and workflow logs get deleted. Monitor
keeps what it saw in `~/mbi-monitor/history.sqlite`:

- how many jobs ran, waited or ended at each collection;
- each job, with its last known state, requests and measurements;
- each change of state, with the time when Monitor saw it;
- each workflow run, with the times of its stages;
- the complete last collection, for `report` and `--saved`.

Monitor sees only what is there when it runs. A job that starts and ends between two
collections has its end in the history, and not its start.

## Look at it

```bash
mbi-monitor history
```

```bash
mbi-monitor history --job 1203
```

```bash
mbi-monitor history --runs
```

```bash
mbi-monitor history --compare 2 1
```

## Size

Records older than 90 days are removed at each collection. Change this with `keep_days`
in the [configuration](configuration.md). At most the last 200,000 jobs are kept. In a
test, 5,000 jobs needed 9 MB and 50,000 needed 93 MB.

## Interruptions and shared home directories

Each collection is saved as one transaction. If it is interrupted, the previous state
stays. Two collections at the same time wait for each other for up to 20 seconds. SQLite
needs working file locks: if your home directory is on a network filesystem without
them, use `--directory` with another place.

Monitor never changes a file that is not its own history. To start again, move the file
away. To keep nothing, use `--no-history`.
