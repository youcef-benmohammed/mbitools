# HPC validation checklist

Nothing in this list has been done yet. Until then, Storage must not be described as
supporting Lustre, GPFS/Spectrum Scale or NFS. Repeat the list for each filesystem.

Use synthetic files in a new directory, never research data. Tell your administrators
before parts C and D.

## A. Record the environment

- [ ] Filesystem type, client and server versions, and mount options
- [ ] Python and Storage versions, from `mbi-storage --version`
- [ ] Whether HSM, compression, replication or snapshots are in use

## B. Correct results

Set `T` to the synthetic directory and `W` to a directory elsewhere.

- [ ] Scan as an ordinary user, then compare the total with `du`. They must be equal,
      or the difference explained:

  ```bash
  mbi-storage scan "$T" -o "$W/scan.sqlite" && mbi-storage summary "$W/scan.sqlite" | head
  ```

  ```bash
  du -s --block-size=1 "$T"
  ```

- [ ] Create a list with GNU find, import it and compare. No change must be shown:

  ```bash
  find "$T" -xdev -printf '%y %s %b %T@ %U %G %D %i %n %u %p\0' > "$W/list"
  ```

  ```bash
  mbi-storage import "$W/list" -o "$W/list.sqlite" && mbi-storage compare "$W/scan.sqlite" "$W/list.sqlite"
  ```

- [ ] Hard links are counted once, and nested mounts or filesets are listed under
      "Not included"
- [ ] A directory without read permission gives status 3 and a warning
- [ ] Modification times are unchanged after a scan

## C. Offline files

This part recalls one or two files if detection fails, so use small ones. Do it with
an administrator who can release files and watch the recall queue.

- [ ] Create two identical files of 10 MB, archive both and release both
- [ ] Confirm that they are released, with `lfs hsm_state` or `mmlsattr -L`
- [ ] Record what the system reports for them:

  ```bash
  stat -c '%s bytes, %b blocks of %B' "$T"/offline*
  ```

- [ ] Scan, then confirm that both files are **still released**
- [ ] Run `duplicates` without options. It must count both files as not read, and they
      must **still be released**:

  ```bash
  mbi-storage duplicates "$W/scan.sqlite" --min-size 1M
  ```

- [ ] Repeat with files that were on disk during the scan and released after it
- [ ] Repeat with a file that keeps a stub or is partly recalled, if your system
      supports this
- [ ] Run once with `--include-offline`. Both files must be recalled and reported as
      duplicates

**If a file is recalled when it must not be, stop.** Do not use `duplicates` on that
system, and report the output of `stat` for the released file.

## D. Performance

- [ ] Run the [benchmark](performance.md) and keep the JSON
- [ ] Ask administrators about the load on metadata servers during the run
- [ ] Scan one large real directory with an acceptable `--max-rate`, and record the
      number of entries, time and memory

## E. Slurm

- [ ] The `sbatch` example in the Storage README works
- [ ] A cancelled job leaves a snapshot that is refused as incomplete

## Report

Record passes and failures in `docs/filesystems.md`, with versions and the date. Remove
real paths, user names and computer names first.
