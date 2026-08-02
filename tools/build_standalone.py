"""Build the single-file standalone version of pipcheckpoint.

Produces `_pipcheckpoint.py` at the repo root by bundling the `core` and
`cli` modules into one self-contained script. Run it directly with:

    python _pipcheckpoint.py save my-env

The leading underscore avoids a module-name collision with the `pipcheckpoint`
package under `src/` (pylint otherwise reports W0406 import-self).
"""

from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SRC = ROOT / "src" / "pipcheckpoint"
OUT = ROOT / "_pipcheckpoint.py"

HEADER = """#!/usr/bin/env python3
\"\"\"pipcheckpoint - snapshot and restore the pip package state of the current
Python environment.

This is the standalone, single-file build (no installation required).
Regenerate with `python tools/build_standalone.py` if you change the source.
Run:  python _pipcheckpoint.py save my-env
\"\"\"

# pylint: disable=duplicate-code

"""


def bundle() -> str:
    """Return the full standalone script source as a single string."""
    core = (SRC / "core.py").read_text(encoding="utf-8")
    cli = (SRC / "cli.py").read_text(encoding="utf-8")

    core = _strip_docstring(core)
    core = _strip_shebang(core)
    cli = _strip_docstring(cli)
    cli = _strip_shebang(cli)
    cli = _strip_relative_imports(cli)
    cli = _strip_future_import(cli)
    cli = _strip_stdlib_imports(cli)
    core = _add_argparse_import(core)

    init = (SRC / "__init__.py").read_text(encoding="utf-8")
    version = re.search(r'__version__ = "([^"]+)"', init).group(1)

    return (
        HEADER
        + core
        + f'\n\n__version__ = "{version}"\n'
        + "\n"
        + cli
        + "\n"
    )


def _strip_docstring(source: str) -> str:
    lines = source.splitlines()
    start = None
    for i, line in enumerate(lines):
        if line.startswith('"""'):
            start = i
            break
    if start is None:
        return source
    if lines[start].rstrip().endswith('"""'):
        return "\n".join(lines[:start] + lines[start + 1 :])
    for i in range(start + 1, len(lines)):
        if lines[i].rstrip().endswith('"""'):
            return "\n".join(lines[:start] + lines[i + 1 :])
    return source


def _strip_shebang(source: str) -> str:
    lines = source.splitlines()
    if lines and lines[0].startswith("#!"):
        return "\n".join(lines[1:])
    return source


def _strip_future_import(source: str) -> str:
    future = "from __future__ import annotations"
    lines = [line for line in source.splitlines() if line.strip() != future]
    return "\n".join(lines)


def _strip_stdlib_imports(source: str) -> str:
    """Drop imports that core already provides (avoid reimported warnings)."""
    dropped = {
        "import argparse",
        "import json",
        "import platform",
        "import sys",
        "from pathlib import Path",
    }
    lines = [line for line in source.splitlines() if line.strip() not in dropped]
    return "\n".join(lines)


def _add_argparse_import(source: str) -> str:
    """Insert the argparse import into core's import block."""
    return source.replace(
        "import importlib.metadata as imeta",
        "import importlib.metadata as imeta\nimport argparse",
        1,
    )


def _strip_relative_imports(source: str) -> str:
    source = re.sub(r"from \.core import \(.*?\)", "", source, flags=re.DOTALL)
    source = re.sub(r"^from \. import __version__\s*$", "", source, flags=re.MULTILINE)
    return source


if __name__ == "__main__":
    OUT.write_text(bundle(), encoding="utf-8")
    print(f"wrote {OUT}")
