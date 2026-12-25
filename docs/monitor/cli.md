# Commands of Monitor

`mbi-monitor --help` and `mbi-monitor COMMAND --help` list every option.

| Command | Does |
|---|---|
| `mbi-monitor` | Collects, saves, prints a summary and makes the dashboard |
| `mbi-monitor scan` | The same without the dashboard. `--format json` gives everything |
| `mbi-monitor report` | Makes the dashboard from the last collection, without Slurm |
| `mbi-monitor jobs` | Lists jobs. Filters: `--state`, `--name`, `--partition` |
| `mbi-monitor workflows` | Shows workflow runs and their stages |
| `mbi-monitor diagnose [JOB]` | Explains problems, for everything or for one job |
| `mbi-monitor history` | Shows earlier collections and changes of state. `--job`, `--runs`, `--compare` |

## Options of every command

| Option | Meaning | Default |
|---|---|---|
| `--directory DIR` | Where Monitor keeps its files | `~/mbi-monitor` |
| `--days N` | Days of job history to ask Slurm for, 1 to 366 | 7 |
| `--workflows DIR` | Also look for workflows here. Can be repeated | |
| `--timeout SECONDS` | Longest wait for one Slurm command | 60 |
| `--no-history` | Do not read or write the history | |

## Options of the dashboard

| Option | Meaning | Default |
|---|---|---|
| `-o`, `--output FILE` | Where to write the page | `dashboard.html` in the directory |
| `--watch [SECONDS]` | Repeat until Ctrl+C. At least 30 seconds | 120 |

An existing file is replaced only if it is a Monitor dashboard.

## Output

- `--format text` is for reading. Unusual characters in names are escaped, and `--top`
  limits its length.
- `--format json` and `--format csv` always contain everything. Times are seconds since
  1970, sizes are bytes, and unknown values are `null` or empty. In CSV, a text that
  starts like a formula gets a `'` in front.
- Warnings go to standard error with JSON and CSV.

## Exit status

| Status | Meaning |
|---|---|
| 0 | Finished |
| 1 | Could not finish. The message says why |
| 2 | Wrong option |
| 3 | Finished, but a source could not be read. See the warnings |
| 130, 143 | Stopped with Ctrl+C, or by the system |

Failed jobs do not change the exit status.
