# Installing pipcheckpoint from a GitHub repo

You do **not** need a PyPI release to use pipcheckpoint. pip can install
directly from a Git repository. This guide covers the common cases.

## Prerequisites

- Python 3.9+ with pip
- [`git`](https://git-scm.com/) on your PATH (pip shells out to `git` to
  clone the repo)
- The package has **no third-party dependencies**, so installation is fast and
  offline-friendly once the clone is fetched.

## 1. Install from the default branch (most common)


```bash
pip install "pipcheckpoint @ git+https://github.com/ntrnt-ops/pipcheckpoint.git"
```

You can also write it without the `pipcheckpoint @` prefix:

```bash
pip install git+https://github.com/ntrnt-ops/pipcheckpoint.git
```

This downloads the source, builds it, installs it into the current Python
environment, and registers the `pipcheckpoint` command on your PATH.

## 2. Install a specific branch, tag, or commit

Append `#egg=pipcheckpoint` and `@<ref>` to the URL:

```bash
# a specific branch
pip install "git+https://github.com/ntrnt-ops/pipcheckpoint.git@main"

# a specific tag
pip install "git+https://github.com/ntrnt-ops/pipcheckpoint.git@v1.0.1"

# a specific commit
pip install "git+https://github.com/ntrnt-ops/pipcheckpoint.git@a1b2c3d"
```

With the full `name @ URL` form (recommended when pinning, so pip knows the
distribution name):

```bash
pip install "pipcheckpoint @ git+https://github.com/ntrnt-ops/pipcheckpoint.git@v1.0.1"
```

## 3. Install from a fork or a private repo

```bash
# fork, e.g. a personal clone under YOUR-GITHUB-USERNAME
pip install "pipcheckpoint @ git+https://github.com/YOUR-GITHUB-USERNAME/pipcheckpoint.git"

# private repo using SSH (no password prompt, needs SSH key configured)
pip install "pipcheckpoint @ git+ssh://git@github.com/ntrnt-ops/pipcheckpoint.git"
```


## 4. Install for development (editable, clone + symlink)

This is the setup you want if you plan to modify the source and test live:

```bash
git clone https://github.com/ntrnt-ops/pipcheckpoint.git
cd pipcheckpoint
pip install -e .
```

Editable installs keep the `pipcheckpoint` command working and reflect your
changes immediately. To switch back to a regular install later:

```bash
pip uninstall pipcheckpoint
pip install "pipcheckpoint @ git+https://github.com/ntrnt-ops/pipcheckpoint.git"
```

## 5. Reinstall / upgrade / pin

Reinstall the latest code from the repo (caches may speed this up):

```bash
pip install --upgrade "pipcheckpoint @ git+https://github.com/ntrnt-ops/pipcheckpoint.git"
```

Pin the exact source in `requirements.txt`:

```
pipcheckpoint @ git+https://github.com/ntrnt-ops/pipcheckpoint.git@v1.0.1
```

## 6. Verify the install

```bash
pipcheckpoint --version
pipcheckpoint list          # prints "no checkpoints found" on a fresh env
python -c "import pipcheckpoint; print(pipcheckpoint.__version__)"
```

## Notes

- Install into the same interpreter/venv you plan to snapshot and restore —
  the command records and restores packages *for that environment*.
- If `git` is missing, pip fails with a message like *"Cannot find command
  'git'"* — install Git and retry.
- On Windows, use `venv\Scripts\pipcheckpoint.exe` if the command is not on
  your global PATH.
- The PyPI route is simply `pip install pipcheckpoint`; use the repo route
  when you want unreleased changes or to avoid PyPI.
