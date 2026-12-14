"""Runs inside the Hunyuan3D-2mv venv (not importable from assetkit): argv = repo weights image.png out.glb seed octree_resolution.

Shape only (no texture model). The input is RGBA and goes in as the `front` view. Tencent's community licence excludes the
EU, UK and South Korea: this adapter is optional and never the default. Weights: tencent/Hunyuan3D-2mv (fp16 shape model),
downloaded on first use into the weights folder.
"""
import os
import sys

repo, weights, img, out, seed, res = sys.argv[1:7]
sys.path.insert(0, repo)
import torch  # noqa: E402
import trimesh  # noqa: E402
from huggingface_hub import snapshot_download  # noqa: E402
from PIL import Image  # noqa: E402

wdir = os.path.join(weights, "Hunyuan3D-2mv")
snapshot_download("tencent/Hunyuan3D-2mv", local_dir=wdir,
                  allow_patterns=["hunyuan3d-dit-v2-mv/config.yaml", "hunyuan3d-dit-v2-mv/model.fp16.safetensors",
                                  "hunyuan3d-vae-v2-0/*"])
from hy3dgen.shapegen import Hunyuan3DDiTFlowMatchingPipeline  # noqa: E402

pipe = Hunyuan3DDiTFlowMatchingPipeline.from_pretrained(wdir, subfolder="hunyuan3d-dit-v2-mv", variant="fp16",
                                                        use_safetensors=True, device="cuda")
m = pipe(image={"front": Image.open(img).convert("RGBA")}, num_inference_steps=50, octree_resolution=int(res),
         num_chunks=20000, generator=torch.Generator("cuda").manual_seed(int(seed)), output_type="trimesh")[0]
trimesh.Trimesh(m.vertices, m.faces, process=False).export(out)
print("HUNYUAN3D", out, len(m.vertices), "vertices", len(m.faces), "triangles")
