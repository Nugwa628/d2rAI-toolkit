"""Hunyuan3D-2mv mesh adapter (shape only, optional, never the default): runs `_hunyuan3d_run.py` in its own venv.

Tencent's community licence excludes the EU, the UK and South Korea: check it before you use this. Settings in
`[monster3d.gen]`: `hunyuan3d_python` (the venv's python), `hunyuan3d_repo` (a Tencent-Hunyuan/Hunyuan3D-2 checkout),
`hunyuan3d_weights` (folder for tencent/Hunyuan3D-2mv, downloaded on first use). The input image goes in as the `front` view;
quality maps to the marching-cubes octree resolution (depth 7 -> 256, 8 -> 320, 9 -> 384).
"""
from __future__ import annotations

from pathlib import Path

RUNNER = Path(__file__).with_name("_hunyuan3d_run.py")
_KEYS = ("hunyuan3d_python", "hunyuan3d_repo", "hunyuan3d_weights")


def resolution(depth) -> int:
    return 64 * depth - 192


def command(src, seed, depth, out, cfg) -> list:
    missing = [k for k in _KEYS if not cfg.get(k)]
    if missing:
        raise ValueError("hunyuan3d adapter: set %s in [monster3d.gen]" % ", ".join(missing))
    for k in ("hunyuan3d_python", "hunyuan3d_repo"):
        if not Path(cfg[k]).exists():
            raise FileNotFoundError("hunyuan3d adapter: %s does not exist: %s" % (k, cfg[k]))
    return [str(cfg["hunyuan3d_python"]), str(RUNNER), str(cfg["hunyuan3d_repo"]), str(cfg["hunyuan3d_weights"]),
            str(src), str(out), str(seed), str(resolution(depth))]


def generate(src, seed, depth, out, cfg) -> Path:
    from ._subproc import run
    return run("hunyuan3d", command(src, seed, depth, out, cfg), out, int(cfg.get("retries", 3)))
