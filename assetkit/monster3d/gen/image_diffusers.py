"""`diffusers` image adapter (an alternative to the default `codex`): FLUX.2 klein 4B (Apache-2.0) on the local GPU.

Runs `_flux2_run.py` as a subprocess in the model's own venv. Settings in `[monster3d.gen]`: `flux2_python` (the venv's
python, diffusers from main), `flux2_weights` (a local copy of black-forest-labs/FLUX.2-klein-4B). `init_image` and `refs`
are passed as reference images (the first is kept). Seeds are honoured; the prompt goes in as an argument, so keep it
short of the Windows command-line limit (about 30000 characters).
"""
from __future__ import annotations

from pathlib import Path

RUNNER = Path(__file__).with_name("_flux2_run.py")
_KEYS = ("flux2_python", "flux2_weights")


def command(prompt, seed, size, out, refs, cfg) -> list:
    missing = [k for k in _KEYS if not cfg.get(k)]
    if missing:
        raise ValueError("diffusers adapter: set %s in [monster3d.gen]" % ", ".join(missing))
    for k in _KEYS:
        if not Path(cfg[k]).exists():
            raise FileNotFoundError("diffusers adapter: %s does not exist: %s" % (k, cfg[k]))
    return [str(cfg["flux2_python"]), str(RUNNER), str(cfg["flux2_weights"]), str(out), str(seed), str(size), prompt,
            *[str(r) for r in refs]]


def generate(prompt, seed, size, out_png, init_image, cfg, refs=()) -> Path:
    from ._subproc import run
    refs = ([init_image] if init_image else []) + list(refs)
    return run("diffusers", command(prompt, seed, size, out_png, refs, cfg), out_png, int(cfg.get("retries", 3)))
