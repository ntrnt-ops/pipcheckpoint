#!/usr/bin/env python3
"""pipcheckpoint - snapshot and restore the pip package state of the current
Python environment.

This is the standalone, single-file build (no installation required).
Regenerate with `python tools/build_standalone.py` if you change the source.
Run:  python _pipcheckpoint.py save my-env
"""

# pylint: disable=duplicate-code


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
import argparse

FILE_VERSION = 1
TOOL_VERSION = "1.0.1"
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

__version__ = "1.0.1"





def cmd_save(args: argparse.Namespace) -> int:
    """Create a checkpoint of the current environment."""
    data = save_checkpoint(args.name, directory=args.dir)
    path = Path(args.dir) / f"{args.name}.json"
    print(f"saved checkpoint '{args.name}' with {len(data['packages'])} packages -> {path}")
    return 0


def cmd_load(args: argparse.Namespace) -> int:
    """Restore the environment to the exact checkpoint state."""
    checkpoint = _read(Path(args.dir), args.name)
    plan = _plan(checkpoint)
    print(f"checkpoint '{args.name}' (created {plan['created_at']})")
    print(f"  python in checkpoint : {plan['state_python']}")
    print(f"  current python       : {platform.python_version()}")
    print(f"  packages in state    : {plan['state_count']}")
    print(f"  to install/pin       : {len(plan['to_install'])}")
    print(f"  to remove            : {len(plan['to_remove'])}")
    if plan["editable"]:
        print("  editable (restored as pinned installs): " + ", ".join(plan["editable"]))

    if args.dry_run:
        print("dry run - no changes applied")
        for name in plan["to_install"]:
            version = plan["versions"][name]
            print(f"  would install {name}=={version}" if version else f"  would install {name}")
        for name in plan["to_remove"]:
            print(f"  would uninstall {name}")
        return 0

    if not plan["to_install"] and not plan["to_remove"]:
        print("environment already matches checkpoint; nothing to do")
        return 0

    if not args.yes:
        confirm = input("apply these changes? [y/N] ").strip().lower()
        if confirm != "y":
            print("aborted")
            return 1

    rc = _apply(plan)
    if rc != 0:
        raise CheckpointError(
            f"loading checkpoint '{args.name}' failed (pip exit code {rc})"
        )
    print(f"restored checkpoint '{args.name}'")
    return 0


def cmd_list(args: argparse.Namespace) -> int:
    """List saved checkpoints."""
    summaries = list_checkpoints(directory=args.dir)
    if not summaries:
        print("no checkpoints found")
        return 0
    for s in summaries:
        if s.get("corrupt"):
            print(f"{s['name']:<20} (corrupt)")
            continue
        print(
            f"{s['name']:<20} created={s['created_at']} "
            f"python={s['python_version']} packages={s['package_count']}"
        )
    return 0


def cmd_show(args: argparse.Namespace) -> int:
    """Print a checkpoint in full."""
    data = _read_checkpoint_json(Path(args.dir), args.name)
    print(json.dumps(data, indent=2))
    return 0


def cmd_delete(args: argparse.Namespace) -> int:
    """Delete a saved checkpoint."""
    if args.yes:
        confirm = "y"
    else:
        confirm = input(f"delete checkpoint '{args.name}'? [y/N] ").strip().lower()
    if confirm != "y":
        print("aborted")
        return 1
    delete_checkpoint(args.name, directory=args.dir)
    print(f"deleted checkpoint '{args.name}'")
    return 0


def _read_checkpoint_json(directory: Path, name: str) -> dict:
    return _read(directory, name)


def build_parser() -> argparse.ArgumentParser:
    """Build the CLI argument parser."""
    parser = argparse.ArgumentParser(
        prog="pipcheckpoint",
        description=(
            "Snapshot and restore the pip package state of the current "
            "Python environment."
        ),
    )
    parser.add_argument(
        "--version", action="version", version=f"pipcheckpoint {__version__}"
    )
    parser.add_argument(
        "--dir",
        dest="dir",
        type=Path,
        default=DEFAULT_DIR,
        help=f"directory holding checkpoint files (default: {DEFAULT_DIR})",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p_save = sub.add_parser("save", help="create a checkpoint of the current env")
    p_save.add_argument("name", help="name for the checkpoint")
    p_save.set_defaults(func=cmd_save)

    p_load = sub.add_parser(
        "load", help="restore the environment to the exact checkpoint state"
    )
    p_load.add_argument("name", help="checkpoint to restore")
    p_load.add_argument(
        "--dry-run", action="store_true", help="show what would change, apply nothing"
    )
    p_load.add_argument("-y", "--yes", action="store_true", help="skip confirmation")
    p_load.set_defaults(func=cmd_load)

    p_list = sub.add_parser("list", help="list saved checkpoints")
    p_list.set_defaults(func=cmd_list)

    p_show = sub.add_parser("show", help="print a checkpoint in full")
    p_show.add_argument("name", help="checkpoint to display")
    p_show.set_defaults(func=cmd_show)

    p_del = sub.add_parser("delete", help="remove a checkpoint")
    p_del.add_argument("name", help="checkpoint to delete")
    p_del.add_argument("-y", "--yes", action="store_true", help="skip confirmation")
    p_del.set_defaults(func=cmd_delete)

    return parser


def main(argv: list[str] | None = None) -> int:
    """Run the CLI and return the process exit code."""
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        return args.func(args)
    except CheckpointError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print("interrupted", file=sys.stderr)
        return 130


if __name__ == "__main__":
    sys.exit(main())
