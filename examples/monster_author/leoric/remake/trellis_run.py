# Runs TRELLIS.2-4B on one crop: shape npz and a PBR-textured glb.
# General; the toolkit's mesh adapter (`gen`, provider trellis2) is the tool for new runs.
"""argv: image out_prefix seed ptype. Writes <prefix>_raw.npz (shape) and <prefix>_tex.glb (PBR, remeshed)."""
import os, sys
img, prefix, seed, ptype = sys.argv[1:5]
repo=os.environ["M3D_TOOLS"] + "/TRELLIS.2"; weights=os.environ["M3D_TOOLS"] + "/weights/TRELLIS.2-4B"; dino=os.environ["M3D_TOOLS"] + "/weights/dinov3-vitl16"
sys.path.insert(0, repo)
os.environ["PYTORCH_CUDA_ALLOC_CONF"]="expandable_segments:True"
os.environ.setdefault("ATTN_BACKEND","sdpa"); os.environ["SPARSE_ATTN_BACKEND"]="xformers"
import numpy as np, torch
from PIL import Image
from trellis2.pipelines import rembg
from trellis2.pipelines import Trellis2ImageTo3DPipeline
rembg.BiRefNet=lambda **kw: None
from trellis2.modules import image_feature_extractor as fe
_init=fe.DinoV3FeatureExtractor.__init__
fe.DinoV3FeatureExtractor.__init__=lambda self, model_name, **kw: _init(self, dino, **kw)
class _Xops:
    class fmha:
        class BlockDiagonalMask:
            @staticmethod
            def from_seqlens(q, kv): return list(zip(q, kv))
    @staticmethod
    def memory_efficient_attention(q, k, v, mask):
        outs, a, b = [], 0, 0
        for lq, lk in mask:
            qq, kk, vv = (t[0, x:x+n].transpose(0,1)[None] for t, x, n in ((q,a,lq),(k,b,lk),(v,b,lk)))
            outs.append(torch.nn.functional.scaled_dot_product_attention(qq,kk,vv)[0].transpose(0,1)); a+=lq; b+=lk
        return torch.cat(outs,0)[None]
sys.modules["xformers"]=type(sys)("xformers"); sys.modules["xformers.ops"]=sys.modules["xformers"].ops=_Xops
pipe=Trellis2ImageTo3DPipeline.from_pretrained(weights); pipe.cuda()
mesh=pipe.run(Image.open(img), seed=int(seed), pipeline_type=ptype)[0]
v=mesh.vertices.detach().float().cpu().numpy(); f=mesh.faces.detach().cpu().numpy().astype(np.int64)
np.savez(prefix+"_raw.npz", v=v, f=f); print("RAW", len(v), len(f), flush=True)
import o_voxel
mesh.simplify(16777216)
glb=o_voxel.postprocess.to_glb(vertices=mesh.vertices, faces=mesh.faces, attr_volume=mesh.attrs, coords=mesh.coords,
    attr_layout=mesh.layout, voxel_size=mesh.voxel_size, aabb=[[-0.5,-0.5,-0.5],[0.5,0.5,0.5]], decimation_target=800000,
    texture_size=4096, remesh=False, remesh_band=1, remesh_project=0, verbose=True)
glb.export(prefix+"_tex.glb"); print("GLB done", flush=True)
