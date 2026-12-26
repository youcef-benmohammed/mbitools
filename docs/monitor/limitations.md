# Known limitations of Monitor

**Validation**

- Monitor was tested on one small Slurm 23.11.4 installation, with recorded output, and
  with the cluster check on one production cluster with Slurm 22.05.8. It was not tested
  with GPUs, with jobs on several nodes, with federated clusters or with other versions.
- GPU use is read from a field that few clusters fill. This was tested only with invented
  values.

**Slurm**

- Only the default cluster is read, and only your own jobs.
- Usage of running jobs is not shown, because Slurm has it only at the end.
- For steps with several tasks, Slurm gives the memory of the largest task only, so there
  is no memory efficiency.
- Without accounting, the result of a job is known only if Monitor runs in the few minutes
  after its end.
- Log paths of running array tasks can be missing.

**Workflows**

- See the limits of [Snakemake](workflows.md#snakemake) and
  [Nextflow](workflows.md#nextflow). Other engines are not supported.
- A workflow engine that waits on another computer cannot be seen.

**Findings**

- They are fixed rules, and can miss a problem or report a normal situation. Monitor does
  not read job logs, so it cannot tell why a program itself failed.
- "Unusual" means unusual among the jobs of the chosen period.

**Dashboard**

- It shows one moment. It lists at most 20,000 jobs, and 500 steps for each run.
- Times are shown in the time zone of the browser. Snakemake writes local times without a
  zone, so run Monitor in the time zone where the workflow ran.
