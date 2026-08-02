#!/usr/bin/env python3
"""pipcheckpoint — snapshot and restore the pip package state of the current
Python environment.

Public API (small on purpose):

    from pipcheckpoint import save_checkpoint, load_checkpoint

    save_checkpoint("my-env")                    # snapshot current env
    load_checkpoint("my-env")                    # restore to that state
    load_checkpoint("my-env", dry_run=True)      # preview what would change
    list_checkpoints()                           # what's saved
    delete_checkpoint("my-env")                  # remove a checkpoint

Checkpoints are JSON state files under `~/.pipcheckpoint` when installed as a
module, or `checkpoints/` in the current directory when running the standalone
`pipcheckpoint.py` (override with the `directory` argument). They are created
manually and can be loaded back any time to restore the exact set of
installed pip packages.
"""

from __future__ import annotations

import json
import os
import platform
import subprocess
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path

import importlib.metadata as imeta

FILE_VERSION = 1
TOOL_VERSION = "1.0.0"
PROTECTED = {"pip", "setuptools", "wheel"}


def _default_dir() -> Path:
    """Default checkpoint directory.

    Standalone (single-file script): `checkpoints/` next to the current dir,
    so checkpoints live with the project you are snapshotting.

    Installed as a module: `~/.pipcheckpoint`, a per-user location.
    """
    if __package__:
        return Path.home() / ".pipcheckpoint"
    return Path("checkpoints")


DEFAULT_DIR = _default_dir()


class CheckpointError(Exception):
    """Raised for checkpoint-related failures."""


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------


def save_checkpoint(name: str, directory: str | Path = DEFAULT_DIR) -> dict:
    """Snapshot the current environment into a checkpoint named `name`.

    Returns the checkpoint data that was written.
    """
    packages = _snapshot()
    data = {
        "file_version": FILE_VERSION,
        "tool_version": TOOL_VERSION,
        "created_at": _now_iso(),
        **_env_metadata(),
        "packages": packages,
    }
    _write_atomic(_path(Path(directory), name), json.dumps(data, indent=2) + "\n")
    return data


def load_checkpoint(
    name: str, directory: str | Path = DEFAULT_DIR, dry_run: bool = False
) -> dict:
    """Restore the environment to the exact state saved in checkpoint `name`.

    With `dry_run=True` nothing is changed; the returned diff shows what would
    happen. Returns a dict like::

        {"to_install": [...], "to_remove": [...], "editable": [...], ...}
    """
    checkpoint = _read(Path(directory), name)
    plan = _plan(checkpoint)

    if dry_run or (not plan["to_install"] and not plan["to_remove"]):
        return plan

    rc = _apply(plan)
    if rc != 0:
        raise CheckpointError(
            f"loading checkpoint '{name}' failed (pip exit code {rc})"
        )
    return plan


def list_checkpoints(directory: str | Path = DEFAULT_DIR) -> list[dict]:
    """Return a summary dict per saved checkpoint in `directory`."""
    directory = Path(directory)
    entries = sorted(directory.glob("*.json")) if directory.is_dir() else []
    summaries = []
    for path in entries:
        name = path.stem
        try:
            data = _read(directory, name)
        except CheckpointError:
            summaries.append({"name": name, "corrupt": True})
            continue
        summaries.append(
            {
                "name": name,
                "created_at": data.get("created_at", "unknown"),
                "python_version": data.get("python_version", "?"),
                "package_count": len(data.get("packages", [])),
            }
        )
    return summaries


def delete_checkpoint(name: str, directory: str | Path = DEFAULT_DIR) -> None:
    """Delete the checkpoint named `name`. Raises CheckpointError if missing."""
    path = _path(Path(directory), name)
    if not path.is_file():
        raise CheckpointError(f"no checkpoint named '{name}' at {path}")
    path.unlink()


# ---------------------------------------------------------------------------
# Internals
# ---------------------------------------------------------------------------


def _path(checkpoint_dir: Path, name: str) -> Path:
    _validate_name(name)
    return checkpoint_dir / f"{name}.json"


def _validate_name(name: str) -> None:
    if not isinstance(name, str) or not name:
        raise CheckpointError("checkpoint name must be a non-empty string")
    if name in (".", "..") or "/" in name or "\\" in name:
        raise CheckpointError(f"invalid checkpoint name: {name!r}")
    if any(ch in name for ch in '\0<>:"|?*'):
        raise CheckpointError(f"invalid checkpoint name: {name!r}")


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _normalize_name(name: str) -> str:
    return name.replace("_", "-").lower()


def _snapshot() -> list[dict]:
    """Return installed distributions as [{name, version, editable}, ...]."""
    packages = []
    for dist in imeta.distributions():
        raw = dist.metadata.get("Name")
        if not raw:
            continue
        packages.append(
            {
                "name": _normalize_name(raw),
                "version": dist.version or "",
                "editable": _is_editable(dist),
            }
        )
    packages.sort(key=lambda p: p["name"])
    return packages


def _is_editable(dist) -> bool:
    """Return True if `dist` was installed in editable mode."""
    try:
        text = dist.read_text("direct_url.json")
    except OSError:
        return False
    if not text:
        return False
    try:
        info = json.loads(text)
    except (json.JSONDecodeError, TypeError):
        return False
    dir_info = info.get("dir_info") or {}
    return bool(dir_info.get("editable"))


def _env_metadata() -> dict:
    return {
        "python_version": platform.python_version(),
        "platform": platform.platform(),
        "executable": sys.executable,
    }


def _read(checkpoint_dir: Path, name: str) -> dict:
    path = _path(checkpoint_dir, name)
    if not path.is_file():
        raise CheckpointError(f"no checkpoint named '{name}' at {path}")
    try:
        with open(path, "r", encoding="utf-8") as fh:
            data = json.load(fh)
    except json.JSONDecodeError as exc:
        raise CheckpointError(f"checkpoint '{name}' is corrupt: {exc}") from exc
    except OSError as exc:
        raise CheckpointError(f"cannot read checkpoint '{name}': {exc}") from exc
    if not isinstance(data, dict):
        raise CheckpointError(f"checkpoint '{name}' is corrupt: expected an object")
    if data.get("file_version") != FILE_VERSION:
        raise CheckpointError(
            f"checkpoint '{name}' has unsupported file_version "
            f"{data.get('file_version')}"
        )
    return data


def _plan(checkpoint: dict) -> dict:
    """Diff checkpoint state against the current env."""
    state_versions = {}
    editable = []
    for pkg in checkpoint.get("packages", []):
        name = _normalize_name(pkg.get("name", ""))
        if not name:
            continue
        state_versions[name] = pkg.get("version", "")
        if pkg.get("editable"):
            editable.append(name)

    current = {p["name"]: p["version"] for p in _snapshot()}

    protected = set(PROTECTED) | _own_names()
    to_remove = sorted(
        name
        for name in current
        if name not in state_versions and name not in protected
    )
    to_install = sorted(
        name
        for name, version in state_versions.items()
        if current.get(name) != version
    )
    return {
        "created_at": checkpoint.get("created_at", "unknown"),
        "state_python": checkpoint.get("python_version", "?"),
        "state_count": len(state_versions),
        "to_install": to_install,
        "to_remove": to_remove,
        "editable": editable,
        "versions": state_versions,
    }


def _own_names() -> set:
    """Names of distributions that belong to this running tool.

    Prevents a load from uninstalling pipcheckpoint while it is running
    (e.g. a checkpoint saved in an env that did not have pipcheckpoint).
    """
    pkg = __package__ or "pipcheckpoint"
    try:
        dist = imeta.distribution(pkg)
    except imeta.PackageNotFoundError:
        return set()
    name = dist.metadata.get("Name")
    if not name:
        return set()
    return {_normalize_name(name)}


def _apply(plan: dict) -> int:
    """Apply a plan via pip. Returns the worst exit code."""
    rc = 0
    if plan["to_install"]:
        specs = []
        for name in plan["to_install"]:
            version = plan["versions"][name]
            specs.append(f"{name}=={version}" if version else name)
        rc = _run_pip(["install", "--upgrade", *specs]) or rc
    if plan["to_remove"]:
        rc = _run_pip(["uninstall", "-y", *plan["to_remove"]]) or rc
    return rc


def _run_pip(args: list[str]) -> int:
    cmd = [sys.executable, "-m", "pip", *args]
    print(">> " + " ".join(cmd))
    return subprocess.call(cmd)


def _write_atomic(path: Path, content: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(
        dir=str(path.parent), prefix=path.stem + ".", suffix=".tmp"
    )
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(content)
        os.replace(tmp_name, path)
    except Exception:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise
