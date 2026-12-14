"""Copy this one file into a mod project to find the d2rAI-toolkit (same rules as docs/toolkit-finder.md).

    from toolkit_boot import find_toolkit
    toolkit = find_toolkit()          # Path to the toolkit; warns or raises on a toolkit.version pin problem

Locating the finder needs the toolkit: env D2R_TOOLKIT, else the nearest `d2rAI-toolkit/tools/toolkit_path.py`
walking up from `start` (default: the current folder). The import then defers to the toolkit's own
`find_toolkit(start, strict)` for the lookup rules and the pin check, so this copy cannot drift from them.

Errors: FileNotFoundError when no toolkit is found; `toolkit_path.PinMismatch` on a pin problem when strict. After
the call `import toolkit_path` returns the toolkit's module (it stays in sys.modules), so catch `toolkit_path.PinMismatch`.
"""
from __future__ import annotations

import importlib
import os
import sys
from pathlib import Path

_FINDER = "toolkit_path.py"


def _is_toolkit(d: Path) -> bool:  # same test as toolkit_path.is_toolkit
    return (d / "modkit").is_dir() and (d / "tools" / _FINDER).is_file()


def _finder_dir(start: Path, env) -> Path:
    given = env.get("D2R_TOOLKIT")
    if given:
        if _is_toolkit(Path(given)):
            return Path(given) / "tools"
        raise FileNotFoundError(f"D2R_TOOLKIT={given} is not a toolkit folder")
    for level in (start, *start.parents):  # a sibling d2rAI-toolkit in any parent folder counts
        for cand in (level, level / "d2rAI-toolkit"):
            if _is_toolkit(cand):
                return cand / "tools"
    raise FileNotFoundError(f"d2rAI-toolkit not found from {start}: set D2R_TOOLKIT")


def find_toolkit(start=None, strict=None, env=None) -> Path:
    env = os.environ if env is None else env
    start = Path(start or Path.cwd()).resolve()
    tools = _finder_dir(start, env)
    sys.path.insert(0, str(tools))
    try:
        sys.modules.pop("toolkit_path", None)  # drop a copy cached from another toolkit; the new one stays in sys.modules
        tp = importlib.import_module("toolkit_path")
    finally:
        sys.path.remove(str(tools))
    return tp.find_toolkit(start, strict, env)
