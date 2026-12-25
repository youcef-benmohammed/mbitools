# Installing Monitor

You need Linux and Python 3.11 or later. Monitor has no other dependency, and does not
need Storage or administrator rights.

Monitor is a release candidate and is not on PyPI yet, so install it from the
repository.

## From the repository

```bash
git clone https://github.com/youcef-benmohammed/mbitools.git
```

```bash
python3 -m venv ~/mbi-monitor-env
```

```bash
~/mbi-monitor-env/bin/pip install ./mbitools/packages/monitor
```

```bash
~/mbi-monitor-env/bin/mbi-monitor --version
```

If the cluster's `python3` is too old, load a newer one first, for example with
`module load python`. The name of the module depends on the cluster.

## Without internet access on the cluster

On another computer with [uv](https://docs.astral.sh/uv/), make the package:

```bash
uv build --package mbitools-monitor
```

Copy `dist/mbitools_monitor-*.whl` to the cluster, and install it there:

```bash
~/mbi-monitor-env/bin/pip install --no-index mbitools_monitor-*.whl
```

## Remove it

Delete the environment. `~/mbi-monitor` holds the dashboard, the history and your
settings, and Monitor puts nothing anywhere else.
