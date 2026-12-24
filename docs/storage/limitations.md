# Known limitations

## Offline files

- **`duplicates` can recall files if the storage hides that they are offline.** Some
  NFS servers and appliances report the full space for them. See the
  [HSM safety guide](hsm-safety.md).
- A file can move to tape between the last check and the read.
- HSM was tested on Lustre only, in a virtual machine and without tape. GPFS/Spectrum
  Scale was not tested at all.

## Totals

- A scan is not instantaneous. Files that change meanwhile can make totals
  inconsistent.
- Allocated space is what the filesystem reports. It can include or leave out
  compression, replication and data on tape, and can differ from quotas.
- Blocks shared by copy-on-write copies are counted for each copy.
- Hard links to files outside the scanned directory are counted in full.
- Other filesystems below the root are not entered. Scan them separately.
- Paths longer than 4,096 bytes are reported as errors.

## Findings

- They use names, sizes and dates only. **They never prove that data is unneeded.**
- Reading a file does not change its modification date, so data in use can seem
  inactive.
- Only Nextflow and Snakemake have rules for their own directories.

## Duplicates

- Only whole files are compared.
- Sparse and compressed files are left out by default, except on Lustre.
- One file is read at a time.

## Scans

- An interrupted scan cannot be resumed.
- There is no speed measurement from a real shared filesystem yet.
- `--max-rate` limits one scan, not several together.

## Privacy

- `--anonymous` hides names. Sizes, dates, file types and the directory structure stay
  visible, and could identify a well-known project.

## Compatibility

- Linux only.
- Before 1.0, a new version can refuse older snapshots.
