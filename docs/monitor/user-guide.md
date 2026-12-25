# User guide for Monitor

## First run

On a login node, in any directory:

```bash
mbi-monitor
```

Monitor then:

1. finds out who you are and what your cluster lets you read;
2. reads your queue, and your job history of the last 7 days;
3. looks for Snakemake and Nextflow runs in the current directory, and in the
   directories of your jobs;
4. looks for problems;
5. saves the result, and writes `~/mbi-monitor/dashboard.html`.

Copy the dashboard to your computer and open it in a browser. For example, run this on
your computer:

```bash
scp login.cluster.example:mbi-monitor/dashboard.html .
```

## Read the dashboard

| Section | Answers |
|---|---|
| Overview | How many jobs run, wait or failed? What needs attention? |
| Slurm jobs | Where is this job, and what did it request and use? Search, sort and filter, then select a row |
| Resources | Which jobs request much more than they use? |
| Workflows | How far is each run, and which stages failed? |
| Failures | Why did jobs fail, or why do they wait? |
| Performance | Which jobs and stages take the most time? |
| Reports | CSV and JSON files, the information sources, and earlier collections |

The top of the page says when the data was collected. The page does not update itself:
after an hour, it says that it is historical. If a source could not be read, a note
says so.

A missing value is never shown as zero. It says "Not available" with the reason, for
example because Slurm records usage only when a job ends.

## Find out why a job failed

```bash
mbi-monitor diagnose 1203
```

```text
[critical] Command not found: job 1203 (qc)
  Evidence:   Exit code 127
  Meaning:    The shell did not find a command. A program can also use this code by itself.
  What to do: Load the module or activate the environment inside the job script.
  Confidence: high
  Jobs:       1203
  Log:        /home/alice/project/slurm-1203.out
```

[How findings are made](findings.md) explains the rules and their limits.

## Follow a workflow

```bash
mbi-monitor --watch
```

This repeats the collection every 2 minutes and rewrites the dashboard, until you press
Ctrl+C. An open page loads the new version by itself, if the browser reads the file in
place. Nothing stays in the background after you stop it.

If Monitor does not find a workflow, name its launch directory:

```bash
mbi-monitor --workflows /scratch/alice/rnaseq
```

Monitor remembers this directory. [Workflows](workflows.md) explains what it reads.

## Compare two runs

```bash
mbi-monitor history --runs
```

```bash
mbi-monitor history --compare 2 1
```

The numbers come from the first command. The second one compares the average time of
each stage.

## Look again without asking Slurm

`jobs`, `workflows` and `diagnose` accept `--saved`, which uses the last collection.
`mbi-monitor report` makes the dashboard from it.
