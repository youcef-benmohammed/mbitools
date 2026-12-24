# MBITools

**My Bioinformatics Tools**: independent, interoperable tools for practical
problems in bioinformatics and scientific computing.

> **Status: foundations only.** No analysis feature exists yet and nothing has
> been released.

## Applications

| Application | Purpose | Status |
|---|---|---|
| [Storage](packages/storage/README.md) | Explain what uses space in scientific and HPC storage, and what to review first | In development |

Other applications will be considered only after Storage is used in practice.

## Principles

- Applications install and release independently.
- Storage never deletes, moves or modifies the data it analyses
  ([decision](docs/adr/0002-storage-is-permanently-read-only.md)).
- Linux and HPC environments come first.
- Results state their evidence and their limits.

## Documentation

- [Contributing](CONTRIBUTING.md)
- [Architecture decisions](docs/adr/README.md)
- [Security policy](SECURITY.md)

## License

[MIT](LICENSE)
