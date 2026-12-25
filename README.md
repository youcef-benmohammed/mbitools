# MBITools

**My Bioinformatics Tools**: independent, interoperable tools for practical
problems in bioinformatics and scientific computing.

> **Status: beta.** Storage 0.1.0 is on
> [PyPI](https://pypi.org/project/mbitools-storage/).
> [Install it](docs/storage/installation.md).

## Applications

| Application | Purpose | Status |
|---|---|---|
| [Storage](packages/storage/README.md) | Explain what uses space in scientific and HPC storage, and what to review first | Beta, 0.1.0 |
| [Monitor](packages/monitor/README.md) | Show how Slurm jobs and Snakemake or Nextflow workflows are doing, and why some failed | Release candidate, not published |

Each one works without the others.

## Principles

- Applications install and release independently.
- Storage never deletes, moves or modifies the data it analyses
  ([decision](docs/adr/0002-storage-is-permanently-read-only.md)).
- Monitor never submits, changes or cancels jobs
  ([decision](docs/adr/0009-monitor-observes-and-never-acts.md)).
- Linux and HPC environments come first.
- Results state their evidence and their limits.

## Storage documentation

**Use it**

- [Installation](docs/storage/installation.md)
- [User guide](docs/storage/user-guide.md)
- [Command reference](docs/storage/cli.md)
- [How findings are made](docs/storage/findings.md)
- [Troubleshooting](docs/storage/troubleshooting.md)

**On shared storage**

- [HPC deployment](docs/storage/hpc-deployment.md)
- [HSM safety: files on tape](docs/storage/hsm-safety.md)
- [Performance](docs/storage/performance.md)
- [Filesystem support](docs/storage/filesystems.md)
- [Validation on real filesystems](docs/storage/validation.md)

**Reference**

- [Known limitations](docs/storage/limitations.md)
- [API and output formats](docs/storage/api.md)
- [Changelog](packages/storage/CHANGELOG.md)

## Monitor documentation

**Use it**

- [Installation](docs/monitor/installation.md)
- [User guide](docs/monitor/user-guide.md)
- [Command reference](docs/monitor/cli.md)
- [Configuration](docs/monitor/configuration.md)
- [How findings are made](docs/monitor/findings.md)
- [History](docs/monitor/history.md)
- [Troubleshooting](docs/monitor/troubleshooting.md)

**On a cluster**

- [Slurm support](docs/monitor/slurm.md)
- [Snakemake and Nextflow](docs/monitor/workflows.md)
- [Shared clusters](docs/monitor/hpc-deployment.md)
- [Performance](docs/monitor/performance.md)
- [Security and privacy](docs/monitor/security.md)

**Reference**

- [Known limitations](docs/monitor/limitations.md)
- [Validation](docs/monitor/validation.md)
- [Architecture](docs/monitor/architecture.md)
- [Changelog](packages/monitor/CHANGELOG.md)

## Project documentation

- [Contributing](CONTRIBUTING.md)
- [Security policy](SECURITY.md)
- [Architecture of Storage](docs/architecture.md)
- [Architecture decisions](docs/adr/README.md)
- [Releasing](docs/releasing.md)
- [Repository security settings](docs/repository-settings.md)

## License

[MIT](LICENSE)
