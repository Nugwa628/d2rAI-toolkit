"""The old name `hdkit` (deprecated, removed the release after the rename): environment variables and folders.

  env_get("ASSETKIT_X", default)   ASSETKIT_X, else the old HDKIT_X (warned once per name), else default
  legacy_dir(new, old)             `new`, unless only the old folder exists

Standard library only: the `hdkit` alias package and RenderDoc-free code may import it.
"""
from __future__ import annotations

import os
import warnings
from pathlib import Path

NEW, OLD = "ASSETKIT_", "HDKIT_"
_warned: set = set()


def env_get(name: str, default=None, environ=None):
    """The environment variable `name` (ASSETKIT_...), else its old HDKIT_... spelling, else `default`."""
    environ = os.environ if environ is None else environ
    v = environ.get(name)
    if v is not None or not name.startswith(NEW):
        return default if v is None else v
    old = OLD + name[len(NEW):]
    v = environ.get(old)
    if v is None:
        return default
    if old not in _warned:
        _warned.add(old)
        warnings.warn("%s is deprecated, set %s instead (removed the release after the hdkit -> assetkit rename)"
                      % (old, name), DeprecationWarning, stacklevel=2)
    return v


def legacy_dir(new, old) -> Path:
    """`new`, unless it does not exist and the old folder does (a work folder made before the rename)."""
    new, old = Path(new), Path(old)
    return old if not new.exists() and old.is_dir() else new
