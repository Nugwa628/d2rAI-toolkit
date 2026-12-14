"""Hunyuan3D-2.1 mesh adapter (shape only, optional, never the default): runs `_hunyuan21_run.py` in its own venv.

Tencent's community licence excludes the EU, the UK and South Korea: check it before you use this, and say so in the
monster's provenance. Settings in `[monster3d.gen]`: `hunyuan21_python` (the venv's python: torch with CUDA 12.8 or later
on an RTX 50 card), `hunyuan21_repo` (a Tencent-Hunyuan/Hunyuan3D-2.1 checkout), `hunyuan21_weights` (a local copy of
tencent/Hunyuan3D-2.1 holding hunyuan3d-dit-v2-1 and hunyuan3d-vae-v2-1). Single image only; quality maps to the
marching-cubes octree resolution (depth 7 -> 256, 8 -> 320, 9 -> 384, 10 -> 512).
"""
from __future__ import annotations

from pathlib import Path

RUNNER = Path(__file__).with_name("_hunyuan21_run.py")
_KEYS = ("hunyuan21_python", "hunyuan21_repo", "hunyuan21_weights")


def resolution(depth) -> int:
    return 512 if depth >= 10 else 64 * depth - 192


def command(src, seed, depth, out, cfg) -> list:
    missing = [k for k in _KEYS if not cfg.get(k)]
    if missing:
        raise ValueError("hunyuan21 adapter: set %s in [monster3d.gen]" % ", ".join(missing))
    for k in ("hunyuan21_python", "hunyuan21_repo"):
        if not Path(cfg[k]).exists():
            raise FileNotFoundError("hunyuan21 adapter: %s does not exist: %s" % (k, cfg[k]))
    return [str(cfg["hunyuan21_python"]), str(RUNNER), str(cfg["hunyuan21_repo"]), str(cfg["hunyuan21_weights"]),
            str(src), str(out), str(seed), str(resolution(depth))]


def generate(src, seed, depth, out, cfg) -> Path:
    from ._subproc import run
    return run("hunyuan21", command(src, seed, depth, out, cfg), out, int(cfg.get("retries", 3)))
