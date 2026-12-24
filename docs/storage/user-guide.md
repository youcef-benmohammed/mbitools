# User guide

This guide follows one question from start to finish: *what fills this project
directory, and what should I look at first?*

Storage never deletes or changes your data. It suggests; you decide.

## 1. Scan

```bash
mbi-storage scan /data/rnaseq -o rnaseq.sqlite
```

This records names, sizes, dates and owners in a **snapshot**, a single file. Contents
are not read. The snapshot must be outside the scanned directory.

If you see `items could not be read`, the snapshot is usable but its totals are too low.
On shared storage, read [HPC deployment](hpc-deployment.md) first.

## 2. See what uses the space

```bash
mbi-storage summary rnaseq.sqlite
```

- **Allocated** is the space used on the storage. **Apparent** is the length of the
  files. [They can differ a lot](filesystems.md#how-to-read-the-numbers).
- **On disk?** appears when files hold data but use no space. They may be on tape, or
  fully sparse.
- **Projects** are the directories directly below the one you scanned. "Newest file"
  shows which are still active.
- **Not included** lists what the totals miss, and why.

Every later command reads the snapshot, so you can run them as often as you like
without loading the storage.

## 3. Find data to review

```bash
mbi-storage findings rnaseq.sqlite
```

Typical results in bioinformatics:

| Finding | Example | Check before you act |
|---|---|---|
| Nextflow work directory | `work/` | Were the results copied, or only linked? Is a run active, or will you use `-resume`? |
| Temporary directory | `sample_STARtmp/` | Is a job still running? |
| Alignment stage | `s1.sorted.bam` next to `s1.sorted.dedup.bam` | Is the later file complete and valid? |
| Uncompressed sequencing | `s1.fastq` | Does another program need it uncompressed? |
| FASTQ made from SRA | `SRR1.sra` next to `SRR1.fastq.gz` | Can it be downloaded again? |
| Inactive directory | Nothing modified for a year | Reading does not change this date |

`CONTAINS RAW DATA` marks a finding that holds files such as FASTQ, which analysis
cannot recreate. Be especially careful with these.

Each rule and its limits are explained in [How findings are made](findings.md).
Findings can overlap, so do not add their sizes together.

Useful variations:

```bash
mbi-storage findings rnaseq.sqlite --min-size 10G --top 10
```

```bash
mbi-storage findings rnaseq.sqlite --older-than 730
```

## 4. Confirm duplicates, if needed

`findings` lists files that only have the same name and size. To know whether their
contents are the same, they must be read:

```bash
mbi-storage duplicates rnaseq.sqlite --min-size 1G --max-read-rate 200M
```

**If any data may be on tape, read the [HSM safety guide](hsm-safety.md) first.**

## 5. Share the result

```bash
mbi-storage report rnaseq.sqlite -o rnaseq.html
```

The page needs no internet access or other files. It contains paths and user names.
To hide them:

```bash
mbi-storage report rnaseq.sqlite -o rnaseq-shared.html --anonymous
```

File types, sizes, dates and the directory structure stay visible. Codes are different
each time, so two anonymous reports cannot be matched by name.

## 6. Follow growth

Scan again later, with the same options, and compare:

```bash
mbi-storage compare rnaseq-january.sqlite rnaseq-june.sqlite --depth 2
```

## Use the results in other programs

`--format tsv` gives one table for a spreadsheet or R, and `--format json` keeps exact
names. For example, the space used by each owner in GB:

```bash
mbi-storage summary rnaseq.sqlite --format tsv | awk -F'\t' '$1 == "owner" {print $6, $5 / 1e9}'
```

`--top` limits the lists of paths in every format. Raise it to get more of them.
