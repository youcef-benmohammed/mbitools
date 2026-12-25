# Releasing

This page uses Storage as the example. Each application has its own versions, tags and
PyPI project.

Only the owner publishes, and a published version cannot be replaced.

## Conditions for a stable release

- [ ] The owner confirms that they have the right to publish the code under the MIT
      license, for example with their employer
- [ ] The [offline file checks](storage/validation.md#offline-files) pass on a system
      with HSM
- [ ] Every check on `main` passes
- [ ] `packages/storage/CHANGELOG.md` has a section with the version

For 0.1.0, the owner accepted the checks on Lustre in a virtual machine, without tape
or a production cluster. This limit is stated in the
[known limitations](storage/limitations.md) and the changelog.

## Once, before the first release

1. Create the approval step. On GitHub, open **Settings > Environments**, create
   `pypi`, add yourself under **Required reviewers**, and allow only the tag pattern
   `storage-v*`.
2. **After** step 1, on [PyPI](https://pypi.org/manage/account/publishing/), add a
   pending publisher:

   | Field | Value |
   |---|---|
   | Project name | `mbitools-storage` |
   | Owner | `youcef-benmohammed` |
   | Repository | `mbitools` |
   | Workflow | `release.yml` |
   | Environment | `pypi` |

   Check that it is listed under **Pending publishers**. After the first upload, it
   belongs to the project and needs no more changes.

No token is needed or stored.

For Monitor, repeat both steps before its first release: allow the tag pattern
`monitor-v*` in the same environment, and add a pending publisher for the project
`mbitools-monitor`. Its tags are `monitor-v` and the version. Before a stable release, run
its [cluster check](monitor/validation.md#check-your-cluster) on a production cluster.

## Each release

1. Tag the commit on `main`:

   ```bash
   git tag -a storage-v0.1.0 -m "Storage 0.1.0" origin/main
   ```

   ```bash
   git push origin storage-v0.1.0
   ```

   The name must start with `storage-v` or `monitor-v`, or nothing happens.

2. The **Release** workflow tests the code, checks the version, builds twice to prove
   that the result is the same, and waits. Compare the checksums in its log with your
   own build, then approve the `pypi` step.
3. Create the GitHub release from the tag, with the changelog section as its text.
4. Install it from PyPI in a new environment, and run `mbi-storage --version`.

## Build it yourself

```bash
SOURCE_DATE_EPOCH=$(git log -1 --format=%ct) uv build --package mbitools-storage
```

## If something is wrong

Yank the version on PyPI, which hides it from new installations, and publish a fixed
one. Do not delete it or move the tag.
