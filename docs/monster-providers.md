# Monster generation providers: benchmark and defaults

The two generation steps of the monster pipeline (`assetkit/monster3d/gen/`, settings in `[monster3d.gen]`) take their
model from config. This page holds what was measured, the defaults, and how to install each. Budget was zero: local open
weights only, plus the Codex image generation a ChatGPT plan already includes (no API key, no separately billed call).

Measured 2026-12 on Windows 11, RTX 5070 Ti 16 GB (sm_120), no nvcc, Python 3.12 venvs with torch 2.10+cu128 (TripoSG:
its own venv, torch 2.11). Seed 42 everywhere. Scores come from `python -m assetkit.monster3d.gen.bench` (mesh gate numbers
from `meshmath.gate` on the raw mesh, silhouette overlap from `qa.iou` against the reference alpha masks).

## Defaults

| Step | Default | Alternatives |
|---|---|---|
| image-to-3D (`mesh`) | `trellis2` (sharpest; MIT, but nvdiffrast is non-commercial, see below) | `triposg` (fallback: softer, faster, lighter, MIT), `hunyuan3d` and `hunyuan21` (optional; Tencent Hunyuan Community License, not valid in the EU, UK or South Korea; Hunyuan3D-2.1 is under the same licence as 2mv) |
| concept images (`image`) | `codex` (a separate Codex worker, ChatGPT login) | `diffusers` (local FLUX.2 klein 4B), `files` (images you supply) |

## Image-to-3D

Inputs, the same for all: one front view cropped to the figure with alpha from its flat background (`gen crop`), and one
head close-up the same way. The side reference is a profile of the same figure in a slightly different pose, so the side
overlap is a rough number, good for ranking only. The geometry metrics describe the raw generator output. "Open"
and "non-manifold" count edges. The runner’s `refine` phase takes closed input meshes.

| | TripoSG (depth 9) | TRELLIS.2-4B (1024_cascade) | Hunyuan3D-2mv (octree 384) |
|---|---|---|---|
| Installed on this PC | yes | yes (unofficial wheels) | yes |
| Seconds, front / head (model load included) | 38 / 50 | 180 / 214 | 103 / 79 |
| GPU memory above idle, front / head | 7.5 / 6.4 GB | 5.3 / 13.5 GB (whole-GPU reading, shared with other work) | 6.9 / 6.9 GB |
| Front overlap with the front reference | 0.919 | 0.869 | 0.875 |
| Side overlap with the side reference | 0.389 | 0.246 | 0.438 |
| Head overlap with the head reference | 0.920 | 0.922 | 0.812 |
| Gate, front: triangles / islands / open / non-manifold | 773k / 7 / 0 / 8 | 4.2M / 19 / 88.7k / 177.6k | 480k / 14 / 0 / 4 |
| Gate, head: triangles / islands | 3.0M / 583 | 12.8M / 81 | 1.5M / 150 |
| Head close-up (looked at, front render of the raw mesh) | sharp horns and fangs, good | sharpest: nostrils, teeth, scale plates | soft, fangs blurry |
| Licence | MIT | MIT code and weights; DINOv3 encoder (Meta DINOv3 licence, gated); **nvdiffrast is non-commercial (research or evaluation only)** | Tencent Community: excludes EU, UK, South Korea (Hunyuan3D-2.1: the same Tencent Hunyuan Community License, same exclusions) |

Reading (benchmark only; the default is now TRELLIS.2, see the real run below): TripoSG is closed enough to refine,
fast, light, MIT, and its overlap is the best on the body. TRELLIS.2 gives the most detailed head and surface but its mesh is not watertight, comes out at 4 to 13 million
triangles (decimate before the mesh gate), takes three to four times as long, and the head run came near the 16 GB limit
when the GPU was shared: use it when a close-up needs the detail and nothing else is on the GPU. Hunyuan3D is softer and
single-view here (the other views of 2mv were not given), and its licence rules out some users, so it stays an optional
adapter. Nothing was tuned per model; a different seed or crop changes every number.

**In a real run (the King Leoric remake, 2026-12).** The benchmark ranks by gate numbers; an authored monster is judged by
how much of the concept survives to the game. There, TRELLIS.2 at depth 10 (`1536_cascade`) gave by far the sharpest
shapes (crown filigree, ribs, skull relief, sword ornament) and a PBR texture good enough to be the final look once baked
onto the game mesh, on the same 16 GB card with nothing else on the GPU. Hunyuan3D-2.1 (`hunyuan21`, shape only) was
softer and stays optional for its licence; TripoSG is the fallback when TRELLIS.2 cannot run. For open TRELLIS.2
output, use the [manual repair and bake route](monster-authoring.md#open-mesh-repair). For each
monster, run the same crops through the candidates and compare the raw outputs under identical clay renders before
choosing ([generator choice](monster-authoring.md#generator-choice)). TRELLIS.2 is the default (`mesh = "trellis2"`,
the first adapter in `gen.MESH`); TripoSG is the fallback and Hunyuan3D-2.1 optional. `gen mesh` with `trellis2` writes
the shape as `OUT.glb` and the generator's PBR (base colour, roughness, metal, 4096 maps) as `OUT.tex.glb`, the
high-poly that `fidelity pbrbake` bakes onto the game mesh.

**Licence limits of the `trellis2` route.** It needs nvdiffrast, whose NVIDIA Source Code License (1-Way Commercial,
section 3.3) allows research or evaluation use only, not commercial use: the route inherits that limit, so use it only
where that is acceptable. The DINOv3 licence has no region exclusion but requires a copy of the licence with any
redistribution, credit in published research that uses it, and bars ITAR and trade-controlled uses (per upstream's GitHub LICENSE.md (2025-08-19)). TRELLIS.2 itself is MIT; because of nvdiffrast the default route fits free, non-commercial mods. A mod sold
or otherwise used commercially sets `mesh = "triposg"` (MIT).

## Concept images

The same two prompts, 1024 x 1024: a front view from text, then a strict side profile with the front as the reference.

| | Codex (default) | FLUX.2 klein 4B (local) |
|---|---|---|
| Seconds, front / side | 62 / 63 | 46 / 27 |
| GPU memory | none (cloud) | 10.2 GB above idle (CPU offload on) |
| Side from the front reference | same creature, strict profile, details kept | same colours, 3/4 turn instead of a profile, softer detail |
| Cost | counts against the ChatGPT plan, no API billing | free, local |
| Licence | OpenAI terms for generated images | Apache-2.0 |

Codex is the default: it keeps a character consistent across views and carries more detail. The Codex adapter is a hard
rule, not a fallback chain: if Codex is not on PATH, not logged in with ChatGPT, or does not return an image, the adapter
stops with the reason and never switches provider on its own. The agent fixes the cause, or sets `diffusers` or `files`
explicitly in config and writes the switch and its reason to the image's `<out.png>.json`
([the run](monster-authoring.md#authoring-from-a-brief)); it is not an owner stop.

## Install

Every model runs in its own venv as a subprocess; paths go in `[monster3d.gen]` (see `assetkit/assetkit.example.toml`).
`py -3 -m pip install uv` then `py -3 -m uv venv --python 3.12 <venv>` gives a 3.12 interpreter when only 3.13 is installed.

- **TripoSG**: check out github.com/VAST-AI-Research/TripoSG, a venv with `diffusers==0.32.2` and `transformers<4.50`;
  weights download on first use.
- **TRELLIS.2** (worked, about 45 minutes): Python 3.12 venv, `torch==2.10.0 torchvision` from the cu128 index, then the
  prebuilt Windows wheels for cumesh, flex_gemm, nvdiffrast and o_voxel from the `wheels/Windows/Torch2100` folder of
  github.com/visualbruno/ComfyUI-Trellis2 (cp312; they need cu128, not cu130: they import `cudart64_12`), `pip install
  --no-deps` them. Also `triton-windows`, `transformers==4.57.1` (v5 breaks the DINOv3 call), `trimesh`, `scipy`,
  `easydict`, `kornia`, `timm`, `opencv-python-headless`, `imageio`, `utils3d` (pinned in the repo's setup.sh). Check out
  github.com/microsoft/TRELLIS.2 and download `microsoft/TRELLIS.2-4B`. There is no flash-attn or xformers wheel for
  Windows: the runner sets dense attention to torch sdpa and stands in a per-sequence sdpa loop for the sparse attention.
  The DINOv3 encoder `facebook/dinov3-vitl16-pretrain-lvd1689m` is gated: download it with your own Hugging Face access
  and set `trellis2_dino` to the folder. The background
  removal model is never needed: the input is RGBA. Shape only; textures are not baked.
- **Hunyuan3D-2mv** (worked): Python 3.12 venv, torch 2.10+cu128, `diffusers==0.35.2`, `transformers==4.57.1`,
  `scikit-image`, `trimesh`, `einops`, `omegaconf`, `pygltflib`, `xatlas`, `accelerate`; check out
  github.com/Tencent-Hunyuan/Hunyuan3D-2 (pure PyTorch for the shape model, no compile). Weights download on first use.
  Read its licence first.
- **Hunyuan3D-2.1** (`hunyuan21`, optional, never the default): shape only, same venv recipe as 2mv, checkout of
  github.com/Tencent-Hunyuan/Hunyuan3D-2.1. Tencent Hunyuan Community License: not valid in the EU, UK or South Korea; read it
  first. The adapter and licence are recorded in the monster's manifest.json (`mesh_generation`).
- **FLUX.2 klein 4B** (worked): Python 3.12 venv, torch 2.10+cu128, diffusers from the main branch (the Flux2 pipelines are
  not in a release yet), `transformers`, `accelerate`, `sentencepiece`; download `black-forest-labs/FLUX.2-klein-4B`
  (about 16 GB, not gated).
- **Codex**: Codex CLI on PATH, `codex login status` reports ChatGPT, `codex features list` shows `image_generation`
  true. No API key is read or needed.

## Not checked

The head close-up was judged by looking at untextured front renders, not by the QA judge. Texture quality (TRELLIS.2 can
bake PBR textures; this adapter does shape only), the mesh gate after the refine step, TRELLIS.2 at 512 or with FP8, and
Hunyuan3D with the extra views were not measured. Peak GPU memory is a whole-GPU reading above the idle level at the start
of the run, so another process on the GPU inflates it. One input figure and one seed: treat the table as a ranking.
