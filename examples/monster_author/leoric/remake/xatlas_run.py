# xatlas charts and packing for a triangle mesh: per-corner UVs.
# General helper.
"""argv: in.npz out.npz res: xatlas charts and packing for a triangle mesh (v, f) -> per-corner uv (F, 3, 2)."""
import sys, numpy as np, xatlas
d = np.load(sys.argv[1]); v, f = d["v"].astype(np.float32), d["f"].astype(np.uint32)
atlas = xatlas.Atlas(); atlas.add_mesh(v, f)
co = xatlas.ChartOptions(); co.max_iterations = 2; co.normal_deviation_weight = 1.0; co.max_cost = 8.0
po = xatlas.PackOptions(); po.resolution = int(sys.argv[3]); po.padding = 4; po.bilinear = True; po.rotate_charts = True; po.blockAlign = False
atlas.generate(co, po)
vmap, idx, uv = atlas[0]
np.savez(sys.argv[2], uv=uv[idx].astype(np.float32))
print("XATLAS", atlas.chart_count, "charts", len(f), "faces", len(vmap), "split verts")
