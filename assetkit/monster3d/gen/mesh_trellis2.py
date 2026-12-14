"""TRELLIS.2 mesh adapter: the shape as OUT.glb and the generator's PBR as OUT.tex.glb; runs `_trellis2_run.py` as a subprocess in TRELLIS.2's own venv.

Settings in `[monster3d.gen]`: `trellis2_python` (the venv's python), `trellis2_repo` (a microsoft/TRELLIS.2 checkout),
`trellis2_weights` (a local copy of microsoft/TRELLIS.2-4B), `trellis2_dino` (a local copy of the DINOv3 ViT-L/16 encoder
that its pipeline.json names; the original is gated on Hugging Face). Quality maps to the pipeline type: depth <= 7 -> 512,
8 -> 1024, 9 -> 1024_cascade, 10 -> 1536_cascade (runs on a 16 GB RTX 5070 Ti: the pipeline lowers the cascade's resolution
itself when a part has too many tokens). Windows install: see docs/monster-providers.md (cu128 wheels for the CUDA extensions).
"""
from __future__ import annotations

from pathlib import Path

RUNNER = Path(__file__).with_name("_trellis2_run.py")
_KEYS = ("trellis2_python", "trellis2_repo", "trellis2_weights", "trellis2_dino")


def pipeline_type(depth) -> str:
    return "512" if depth <= 7 else "1024" if depth == 8 else "1024_cascade" if depth == 9 else "1536_cascade"


def command(src, seed, depth, out, cfg) -> list:
    missing = [k for k in _KEYS if not cfg.get(k)]
    if missing:
        raise ValueError("trellis2 adapter: set %s in [monster3d.gen]" % ", ".join(missing))
    for k in _KEYS:
        if not Path(cfg[k]).exists():
            raise FileNotFoundError("trellis2 adapter: %s does not exist: %s" % (k, cfg[k]))
    return [str(cfg["trellis2_python"]), str(RUNNER), str(cfg["trellis2_repo"]), str(cfg["trellis2_weights"]),
            str(cfg["trellis2_dino"]), str(src), str(out), str(seed), pipeline_type(depth)]


def generate(src, seed, depth, out, cfg) -> Path:
    from ._subproc import run
    return run("trellis2", command(src, seed, depth, out, cfg), out, int(cfg.get("retries", 3)))
