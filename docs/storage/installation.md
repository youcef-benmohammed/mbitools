# Install Storage

You need Linux and Python 3.11 or later. Check with `python3 --version`. The only
dependency, Jinja2, is installed automatically. No administrator rights, compiler or
service is needed.

> Storage is not on PyPI yet. Until it is, install it from the repository.

## With pip

Use a virtual environment, so that nothing else on the system changes:

```bash
python3 -m venv ~/mbi-storage
```

```bash
~/mbi-storage/bin/pip install "mbitools-storage @ git+https://github.com/youcef-benmohammed/mbitools#subdirectory=packages/storage"
```

```bash
~/mbi-storage/bin/mbi-storage --version
```

To type only `mbi-storage`, add the directory to your path:

```bash
export PATH="$HOME/mbi-storage/bin:$PATH"
```

## With uv

```bash
uv tool install "mbitools-storage @ git+https://github.com/youcef-benmohammed/mbitools#subdirectory=packages/storage"
```

## When the system Python is too old

Many clusters have an older `python3`. Look for a newer one first:

```bash
module avail python
```

Otherwise create one with conda or mamba:

```bash
mamba create -n mbi-storage python=3.12 pip
```

Then use its `pip` as above. Load the same module or environment in batch jobs.

## Without internet access

On a computer with internet access, Linux and the **same Python version and
processor type**, collect the packages from a copy of the repository:

```bash
pip wheel ./packages/storage -w wheels
```

Copy the `wheels` directory to the cluster, then install from it:

```bash
~/mbi-storage/bin/pip install --no-index --find-links wheels mbitools-storage
```

## For everyone on a cluster

Install into a versioned directory and make it available with your module system:

```bash
python3.12 -m venv /apps/mbi-storage/0.1.0
```

Python environments cannot be moved, so create it at its final path. See
[HPC deployment](hpc-deployment.md).

## Update or remove

Run the install command again with `--upgrade`, or delete the environment's directory.
Storage keeps no configuration, cache or other files outside it. Snapshots and reports
are where you created them.

A new version may refuse snapshots made by an older one. Keep the version with the
snapshots if you need to read them for a long time.
