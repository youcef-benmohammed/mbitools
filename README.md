# MBITools

**My Bioinformatics Tools**: independent, interoperable tools for practical
problems in bioinformatics and scientific computing.

> **Status: beta.** Storage 0.1.0 is complete but not published on PyPI yet.
> [Install it from this repository](docs/storage/installation.md).

## Applications

| Application | Purpose | Status |
|---|---|---|
| [Storage](packages/storage/README.md) | Explain what uses space in scientific and HPC storage, and what to review first | Beta, 0.1.0 |

Other applications will be considered only after Storage is used in practice.

## Principles

- Applications install and release independently.
- Storage never deletes, moves or modifies the data it analyses
  ([decision](docs/adr/0002-storage-is-permanently-read-only.md)).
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

## Project documentation

- [Contributing](CONTRIBUTING.md)
- [Security policy](SECURITY.md)
- [Architecture](docs/architecture.md)
- [Architecture decisions](docs/adr/README.md)
- [Releasing](docs/releasing.md)
- [Repository security settings](docs/repository-settings.md)

## License

[MIT](LICENSE)
