"""pipcheckpoint — snapshot and restore the pip package state of the current
Python environment.

Public API (small on purpose):

    from pipcheckpoint import save_checkpoint, load_checkpoint

    save_checkpoint("my-env")                # snapshot current env
    load_checkpoint("my-env")                # restore to that exact state
    load_checkpoint("my-env", dry_run=True)  # preview what would change
    list_checkpoints()                       # what's saved
    delete_checkpoint("my-env")              # remove a checkpoint

Checkpoints are JSON state files under `~/.pipcheckpoint` when installed as a
module, or `checkpoints/` in the current directory when running the standalone
`pipcheckpoint.py`. Create them manually, load them back any time.
"""

from __future__ import annotations

# pylint: disable=import-self, redefined-builtin
from .core import (
    DEFAULT_DIR,
    CheckpointError,
    delete_checkpoint,
    list_checkpoints,
    load_checkpoint,
    save_checkpoint,
)

__version__ = "1.0.1"

__all__ = [
    "DEFAULT_DIR",
    "CheckpointError",
    "save_checkpoint",
    "load_checkpoint",
    "list_checkpoints",
    "delete_checkpoint",
    "__version__",
]
