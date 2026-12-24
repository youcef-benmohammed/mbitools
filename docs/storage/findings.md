# How findings are made

`mbi-storage findings` looks for data that may be worth reviewing. It uses only the
metadata in a snapshot: names, sizes, dates and positions in the directory tree. It
does not read file contents.

**A finding never means that data is safe to delete.** Confidence describes how
reliable the detection is, not whether the data is needed.

## Rules

| Rule | Category | Confidence | What it means | What to check |
|---|---|---|---|---|
| `temporary-directory` | Temporary data | medium | The name is commonly used for temporary data. | Make sure that no running job uses it and that no result was left in it. |
| `temporary-file` | Temporary data | medium | The name matches files left by interrupted tools, downloads or crashes. | Make sure that no running job is writing to it. |
| `cache` | Temporary data | high | The name belongs to a cache that its tool can normally rebuild. | Rebuilding can need time, network access or versions no longer available. |
| `nextflow-work` | Pipeline and intermediate data | high | The directory has the layout of Nextflow task directories. | Published results can be symlinks into it, and -resume needs it. |
| `snakemake-state` | Pipeline and intermediate data | high | Snakemake keeps environments, metadata and shadow copies here. | Snakemake uses it to decide which steps to run again. |
| `alignment-stage` | Pipeline and intermediate data | medium | A BAM file with a later stage in its name is in the same directory. | Make sure that the later file is complete and keeps every read you need. |
| `converted-alignment` | Potentially redundant data | medium | A BAM or CRAM file with the same base name is in the same directory. | Validate the BAM or CRAM file first; only the names were compared. |
| `compressed-copy` | Potentially redundant data | medium | The same name with a compression suffix is in the same directory. | Compare the contents. Some tools need the uncompressed file. |
| `extracted-archive` | Potentially redundant data | medium | A directory with the name of the archive is next to it. | The directory may be incomplete or changed since extraction. |
| `converted-sra` | Potentially redundant data | medium | FASTQ files with the same accession are in the same directory. | Check that the FASTQ files are complete and which form you must keep. |
| `duplicate-candidate` | Potentially redundant data | low | Several files have the same name and size. Contents were not compared. | Compare them with 'mbi-storage duplicates'. Copies can be intentional. |
| `uncompressed-sequencing` | Storage optimization | high | FASTQ, SAM and VCF files are usually much smaller when compressed. | Use a format that your tools read, and verify it before replacing data. |
| `old-bam` | Storage optimization | medium | CRAM is usually smaller than BAM for data that is rarely used. | CRAM needs the exact reference sequence to be kept. |
| `many-small-files` | Storage optimization | high | At least 10,000 files that average less than 64 KiB can slow shared storage and use up file quotas. | Check what reads the files before grouping them in an archive. |
| `inactive-directory` | Archive candidates | medium | No file below the directory was modified within the chosen period. | Data can be read without being modified, so ask its owner. Copying tools can also preserve old dates. |
| `difficult-name` | Project organization | high | The name has spaces, control characters or bytes that are not UTF-8. | Renaming can break scripts, links and records that use the old name. |

## How rules are applied

- Items smaller than `--min-size` (default: 1 MiB) are left out, except
  `many-small-files` and `difficult-name`.
- When a whole directory is reported as temporary, cache or pipeline data, its
  contents are not reported again. Only the topmost directory is listed. If raw
  sequencing data is inside, the evidence says so.
- Other groups can overlap. For example, an old SAM file can be in an inactive
  directory. Do not add the sizes of groups together.
- An empty file never counts as a compressed, converted or later version.
- Ages are measured from the start of the scan, so a snapshot always gives the same
  results. `--older-than` sets the limit (default: 365 days).
- A directory is not called inactive if part of it could not be read, was excluded or
  is on another filesystem.
- A file with several hard links uses space once. Removing one link frees nothing.

## Known limits

- File types come from names. A wrongly named file is wrongly classified.
- Tool-specific layouts can change, and tools other than Nextflow and Snakemake have
  no rule yet.
- Modification dates can be wrong after copying or extracting data.
- Space freed can be smaller than shown if the filesystem shares or compresses data.
