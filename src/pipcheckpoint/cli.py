"""Command-line interface for pipcheckpoint."""

from __future__ import annotations

import argparse
import json
import platform
import sys
from pathlib import Path

from . import __version__
from .core import (
    DEFAULT_DIR,
    CheckpointError,
    _apply,
    _plan,
    _read,
    delete_checkpoint,
    list_checkpoints,
    save_checkpoint,
)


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
