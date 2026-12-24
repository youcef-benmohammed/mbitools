# MBITools

**My Bioinformatics Tools**: independent, interoperable tools for practical
problems in bioinformatics and scientific computing.

> **Status: early development.** Storage 0.1.0 is a release candidate. Nothing has been
> published yet.

## Applications

| Application | Purpose | Status |
|---|---|---|
| [Storage](packages/storage/README.md) | Explain what uses space in scientific and HPC storage, and what to review first | Release candidate |

Other applications will be considered only after Storage is used in practice.

## Principles

- Applications install and release independently.
- Storage never deletes, moves or modifies the data it analyses
  ([decision](docs/adr/0002-storage-is-permanently-read-only.md)).
- Linux and HPC environments come first.
- Results state their evidence and their limits.

## Documentation

- [Contributing](CONTRIBUTING.md)
- [Architecture](docs/architecture.md)
- [How findings are made](docs/findings.md)
- [Filesystem support](docs/filesystems.md)
- [Files on tape and other offline storage](docs/offline-files.md)
- [Performance on shared storage](docs/performance.md)
- [HPC validation checklist](docs/hpc-validation.md)
- [Repository security settings](docs/repository-settings.md)
- [Architecture decisions](docs/adr/README.md)
- [Security policy](SECURITY.md)

## License

[MIT](LICENSE)
