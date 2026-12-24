# 0003: Python and minimal dependencies

## Status

Accepted, 2026-12-24.

## Context

Storage must install easily on clusters, often without administrator rights or
direct internet access. Its contributors are likely to know Python.

## Decision

- Support Linux and Python 3.11 or later.
- Prefer the standard library. Each runtime dependency needs a justification.
- Jinja2 is accepted for HTML reports, because its automatic escaping protects them
  from hostile file names. It is currently the only direct dependency.
- Consider a compiled component only if profiling on a real cluster shows that
  Python is the bottleneck.

## Consequences

- Clusters whose system Python is older need an environment module, Conda, uv or a
  container.
- Performance on Lustre, GPFS and NFS is unknown until measured there.
