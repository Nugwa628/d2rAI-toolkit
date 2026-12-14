"""Runs inside the Hunyuan3D-2.1 venv (not importable from assetkit): argv = repo weights image.png out.glb seed octree_resolution.

Shape only. The input is RGBA (no background removal). weights is a local copy of tencent/Hunyuan3D-2.1.
"""
import sys

repo, weights, img, out, seed, res = sys.argv[1:7]
sys.path[:0] = [repo, repo + "/hy3dshape"]
import torch  # noqa: E402
import trimesh  # noqa: E402
from PIL import Image  # noqa: E402
from hy3dshape.pipelines import Hunyuan3DDiTFlowMatchingPipeline  # noqa: E402

pipe = Hunyuan3DDiTFlowMatchingPipeline.from_pretrained(weights)
m = pipe(image=Image.open(img).convert("RGBA"), num_inference_steps=50, octree_resolution=int(res), num_chunks=20000,
         generator=torch.Generator("cuda").manual_seed(int(seed)), output_type="trimesh")[0]
trimesh.Trimesh(m.vertices, m.faces, process=False).export(out)
print("HUNYUAN21", out, len(m.vertices), "vertices", len(m.faces), "triangles")
