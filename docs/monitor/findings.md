# How findings are made

Findings come from fixed rules, listed here. There is no artificial intelligence and no
external service. The same data always gives the same findings.

Each finding has a severity, the affected job, rule or workflow, the evidence, an
explanation, a suggested action and a confidence:

| Confidence | Meaning |
|---|---|
| confirmed | Slurm or the workflow engine recorded exactly this |
| high | The evidence rarely has another explanation |
| medium | Likely, but another explanation is possible |
| low | Only a hint |

Jobs are grouped if they run the same rule of the same workflow, or have the same name.

## Failures

Each failed job is explained by the first rule that fits.

| Finding | Evidence | Confidence |
|---|---|---|
| Out of memory | Slurm recorded `OUT_OF_MEMORY` for the job or a step | confirmed |
| Time limit reached | State `TIMEOUT` | confirmed |
| Stopped by the cluster | `NODE_FAIL`, `PREEMPTED` and similar states | confirmed |
| Killed, possibly for lack of memory | Signal 9 or exit code 137, without a memory record | medium if at least 90% of the memory was used, or else low |
| Command not found, and other known codes | Exit codes 126, 127, 134 and 139 | high |
| Job failed | Any other code | confirmed, but the reason is only in the log |
| Fails again and again | At least 3 failures of the same work, in at least 2 submissions | high |
| Workflow steps failed | A failed step that has no explained Slurm job | confirmed |
| Workflow failed | The run failed without a failed step | confirmed |
| Workflow probably interrupted | The log has no ending, and nothing shows that it runs | medium |

Cancelled jobs are not failures.

## Waiting and running jobs

| Finding | Evidence |
|---|---|
| Will not start as submitted | A reason such as `DependencyNeverSatisfied` or `PartitionTimeLimit` |
| On hold | `JobHeldUser` or `JobHeldAdmin` |
| Waiting for a long time | More than 24 hours. This can be normal on a busy cluster |
| Close to its time limit | A running job used 90% of its time |

## Resources

These use only jobs that completed and ran for at least 10 minutes. A request must suit
the most demanding job, so a group is judged by its highest value.

| Finding | Rule |
|---|---|
| Allocated CPUs were mostly idle | Several CPUs, and less than 50% used |
| Much more memory than needed | Less than 30% used, and at least 4 GiB unused. The suggestion is the highest value plus 50% |
| Much more time than needed | Less than 10% of a limit of at least 4 hours |
| Allocated GPUs were mostly idle | Slurm measured less than 20% |

They are suggestions. The next input can be larger, and Slurm can miss short peaks.

## Performance

| Finding | Rule |
|---|---|
| Took much longer than usual | At least 6 jobs of the same kind, 3 times the median and 10 minutes longer |
| One stage takes most of the time | At least 3 stages, 30 minutes in total, and one stage with 50% |

The time of a stage adds up steps that may run at the same time. It shows where work is
spent, and not always what makes you wait.

The limits can be changed in the [configuration](configuration.md).
