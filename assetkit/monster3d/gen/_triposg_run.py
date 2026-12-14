"""Runs inside TripoSG's venv (not importable from assetkit): argv = repo weights image.png out.glb seed depth."""
import os
import sys

repo, weights, img, out, seed, depth = sys.argv[1:7]
sys.path[:0] = [repo, os.path.join(repo, "scripts")]
import numpy as np  # noqa: E402
import torch  # noqa: E402
import trimesh  # noqa: E402
from huggingface_hub import snapshot_download  # noqa: E402
from image_process import prepare_image  # noqa: E402
from triposg.pipelines.pipeline_triposg import TripoSGPipeline  # noqa: E402

wdir = os.path.join(weights, "TripoSG")
snapshot_download(repo_id="VAST-AI/TripoSG", local_dir=wdir)
pipe = TripoSGPipeline.from_pretrained(wdir).to("cuda", torch.float16)
pil = prepare_image(img, bg_color=np.array([1.0, 1.0, 1.0]), rmbg_net=None)
o = pipe(image=pil, generator=torch.Generator(device="cuda").manual_seed(int(seed)), num_inference_steps=50,
         guidance_scale=7.0, use_flash_decoder=False, hierarchical_octree_depth=int(depth)).samples[0]
m = trimesh.Trimesh(o[0].astype(np.float32), np.ascontiguousarray(o[1]))
m.export(out)
print("TRIPOSG", out, len(m.vertices), "vertices", len(m.faces), "triangles")
