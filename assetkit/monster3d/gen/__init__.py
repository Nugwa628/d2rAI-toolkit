"""Providers for the two generation steps of the monster pipeline, chosen in assetkit.toml `[monster3d.gen]`.

  generate_mesh(image_rgba_path, seed, quality, out_glb)            -> out_glb
  generate_image(prompt, seed, size, out_png, init_image=None, refs=())  -> out_png

Meshes are plain .glb files (no Draco or quantization), which meshmath.read_glb reads.

The pipeline never names a model: it calls these two functions, which look the adapter up by name. An adapter is one
module in this folder with a `generate(...)` taking the arguments below plus the settings dict; a new backend is one
file and one line in MESH or IMAGE. Settings come from `[monster3d.gen]` (keys `mesh` / `image` pick the adapter, the
other keys belong to the adapters). Paid adapters are out of scope (budget 0).

Defaults and measurements: docs/monster-providers.md. Each model runs in its own venv as a subprocess (nothing is imported here).
"""
from __future__ import annotations

import importlib
from pathlib import Path

MESH = {"trellis2": "mesh_trellis2", "triposg": "mesh_triposg",   # the first is the default
        "hunyuan3d": "mesh_hunyuan3d", "hunyuan21": "mesh_hunyuan21"}
IMAGE = {"codex": "image_codex", "files": "image_files", "diffusers": "image_diffusers"}
LICENCE = {"triposg": "MIT", "trellis2": "MIT code and weights; DINOv3 encoder (Meta DINOv3 licence); nvdiffrast non-commercial",
           "hunyuan3d": "Tencent Hunyuan Community License (not valid in the EU, UK or South Korea)",
           "hunyuan21": "Tencent Hunyuan Community License (not valid in the EU, UK or South Korea)"}
QUALITY = {"low": 7, "medium": 8, "high": 9}     # octree depth; 9 is what the pilot used


def settings() -> dict:
    """The `[monster3d.gen]` table (empty when there is no config)."""
    from assetkit.monster3d import common
    from assetkit import site
    cfg = dict(common._site_cfg().get("gen", {}) or {})
    for k in ("triposg_python", "triposg_repo", "triposg_weights", "trellis2_python", "trellis2_repo", "trellis2_weights",
              "trellis2_dino", "hunyuan3d_python", "hunyuan3d_repo", "hunyuan3d_weights", "hunyuan21_python", "hunyuan21_repo",
              "hunyuan21_weights", "flux2_python", "flux2_weights",
              "files_dir", "codex"):
        if cfg.get(k) and (k != "codex" or "/" in cfg[k] or "\\" in cfg[k]):
            cfg[k] = site._path(cfg[k])
    return cfg


def _adapter(kind: str, table: dict, cfg: dict, name=None):
    name = name or cfg.get(kind) or next(iter(table))
    if name not in table:
        raise ValueError("unknown %s adapter %r; available: %s" % (kind, name, ", ".join(sorted(table))))
    return importlib.import_module("%s.%s" % (__name__, table[name]))


def octree_depth(quality) -> int:
    if isinstance(quality, str) and quality in QUALITY:
        return QUALITY[quality]
    try:
        d = int(quality)
    except (TypeError, ValueError):
        d = 0
    if not 6 <= d <= 10:
        raise ValueError("quality must be one of %s or an octree depth 6..10, got %r" % (", ".join(QUALITY), quality))
    return d


def mesh_provenance(adapter=None, cfg=None) -> dict:
    """The adapter that generate_mesh uses and its licence, for the monster's provenance."""
    cfg = settings() if cfg is None else cfg
    name = adapter or cfg.get("mesh") or next(iter(MESH))
    return {"adapter": name, "licence": LICENCE.get(name, "unknown")}


def generate_mesh(image_rgba_path, seed=42, quality="high", out_glb="mesh.glb", adapter=None, cfg=None) -> Path:
    cfg = settings() if cfg is None else cfg
    src = Path(image_rgba_path)
    if not src.is_file():
        raise FileNotFoundError("input image not found: %s" % src)
    depth = octree_depth(quality)
    out = Path(out_glb)
    if out.suffix.lower() != ".glb":
        raise ValueError("out_glb must end in .glb: %s" % out)
    mod = _adapter("mesh", MESH, cfg, adapter)
    out.parent.mkdir(parents=True, exist_ok=True)
    return mod.generate(src, int(seed), depth, out, cfg)


def generate_image(prompt, seed=42, size=1024, out_png="image.png", init_image=None, refs=(), adapter=None, cfg=None) -> Path:
    cfg = settings() if cfg is None else cfg
    if not str(prompt).strip():
        raise ValueError("prompt is empty")
    if int(size) < 64:
        raise ValueError("size must be at least 64, got %r" % size)
    for f in ([init_image] if init_image else []) + list(refs):
        if not Path(f).is_file():
            raise FileNotFoundError("reference image not found: %s" % f)
    mod = _adapter("image", IMAGE, cfg, adapter)
    out = Path(out_png)
    out.parent.mkdir(parents=True, exist_ok=True)
    return mod.generate(str(prompt), int(seed), int(size), out, init_image, cfg, tuple(refs))
