# 0009: Monitor observes and never acts

## Status

Accepted, 2026-12-25.

## Context

Monitor runs on login nodes that many people share, with the rights of its user. A
mistake could cancel jobs, load the Slurm controller, or show private data. Slurm's
accounting and the workflow logs already hold most of what users want to know.

## Decision

- Monitor starts only four queries of Slurm, from one list in the code. It has no option
  to cancel, submit or change jobs, and will not get one.
- It asks only for the jobs of the current user, and reads only files of that user. No
  option selects another user.
- It writes only its own directory. It replaces a file only if it made it.
- It reads the logs of workflow engines, but never the contents of job logs. It shows
  their paths.
- Command lines are never saved, because they can hold passwords.
- There is no service and no server. The dashboard is one offline file, and repeating is
  explicit, with at least 30 seconds between two collections.
- A missing value stays missing, with its reason. It is never estimated or shown as zero.
- The history is one SQLite file without write-ahead logging, which does not work on NFS.
- There are no dependencies outside Python's standard library.

## Consequences

- Monitor needs no approval as a service, and works without internet access.
- It cannot say why a program failed, only where its log is.
- Usage of running jobs is not available, because measuring it would mean connecting to
  compute nodes.
- Changes between two collections can be missed.
