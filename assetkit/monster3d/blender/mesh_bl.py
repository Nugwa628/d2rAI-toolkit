"""Blender (headless) side of the monster mesh refine step: a generated body (and re-generated parts) -> one closed, single-island,
in-budget mesh with UVs. The numpy parts (glb reader, landmarks, polar ratio grid, islands, gate) are in assetkit/monster3d/meshmath.py.

  blender -b --factory-startup -noaudio --python mesh_bl.py -- refine <spec.json> <out.npz>

spec.json (paths absolute):
  body        .glb (glTF axes) or .npz (verts, faces; already in Blender axes, then only `height` scales it)
  height      body height in the unit's Blender units
  forward     glTF forward axis of the glb: "+z" (default), "-z", "+x", "-x"
  offset      [x, y] added to the trunk centre (e.g. a rig's spine line), default [0, 0]
  tris        triangle budget: an int, or a path to a donor's exported lod0 npz (its `tris` count is the budget)
  voxel       remesh voxel size, default height / 1000
  symmetric   true to mirror the +x side onto -x; default false (an asymmetric monster keeps both sides as generated)
  parts       [{"file": part.npz, "region": {...}}]: parts already placed in body space, grafted in order; the region keys of
              meshmath.default_region override the neck landmark (origin, axis, h_full, h_end, part_cut, ...)
  neck        optional {"lo": .7, "hi": .85} (fractions of the height) bracketing the neck landmark the default region uses;
              a part's region.origin gives it outright
  min_floor   lowest allowed z (default 0)

Writes out.npz (verts, faces, uv per face corner (n, 3, 2)), out_high.npz (verts, faces: the bake source, the generated surface
with the same cuts and placed, morphed parts as the game mesh but at full resolution: no voxel fuse, seam smooth or decimate) and prints `GATE {json}`; exit code 1 when the gate fails.
Functions take and return (verts, faces) arrays, so the runner can call them in sequence.
"""
import importlib.util
import json
import sys
from pathlib import Path

import bpy
import numpy as np

_p = Path(__file__).resolve().parents[1] / "meshmath.py"
_s = importlib.util.spec_from_file_location("meshmath", _p)
mm = importlib.util.module_from_spec(_s); _s.loader.exec_module(mm)


def _obj(v, f):
    me = bpy.data.meshes.new("m"); me.from_pydata(np.asarray(v, np.float64).tolist(), [], np.asarray(f).tolist())
    ob = bpy.data.objects.new("m", me); bpy.context.scene.collection.objects.link(ob)
    bpy.ops.object.select_all(action="DESELECT"); ob.select_set(True); bpy.context.view_layer.objects.active = ob
    return ob


def _arrays(ob, remove=True):
    me = ob.data; me.calc_loop_triangles()
    v = np.empty(len(me.vertices) * 3, np.float64); me.vertices.foreach_get("co", v)
    t = np.empty(len(me.loop_triangles) * 3, np.int32); me.loop_triangles.foreach_get("vertices", t)
    if remove:
        bpy.data.objects.remove(ob); bpy.data.meshes.remove(me)
    return v.reshape(-1, 3), t.reshape(-1, 3)


def capped_bisect(v, f, origin, normal, keep_above, reach=None):
    """Cut by the plane (origin, normal) and cap the cut, so the piece stays a closed volume (an open cut double-shells in a
    voxel remesh). keep_above keeps the side the normal points to. With `reach` (keep_above false only) only the piece beyond
    the plane connected to the cut's ring within `reach` of `origin` is cut away (meshmath.cut_faces), the rest is kept."""
    import bmesh
    ob = _obj(v, f)
    bpy.ops.object.mode_set(mode="EDIT"); bpy.ops.mesh.select_all(action="SELECT")
    bpy.ops.mesh.remove_doubles(threshold=1e-5)
    if reach is not None:                      # welded first: a seam split would cut the piece into islands
        bm = bmesh.from_edit_mesh(ob.data)
        bm.verts.index_update(); bm.faces.ensure_lookup_table()
        vv = np.array([x.co[:] for x in bm.verts])
        ff = np.array([[x.index for x in fc.verts] for fc in bm.faces])
        sel = mm.cut_faces(vv, ff, np.asarray(origin, float), normal, 0.0, reach)
        for x in (*bm.verts, *bm.edges, *bm.faces):
            x.select = False
        for i in np.nonzero(sel)[0]:
            bm.faces[int(i)].select_set(True)
        bmesh.update_edit_mesh(ob.data)
    bpy.ops.mesh.bisect(plane_co=tuple(origin), plane_no=tuple(normal), use_fill=True, clear_inner=keep_above,
                        clear_outer=not keep_above)
    bpy.ops.object.mode_set(mode="OBJECT")
    return _arrays(ob)


def voxel_remesh(v, f, size):
    """Voxel remesh (the input must be closed). Returns triangles."""
    ob = _obj(v, f)
    ob.data.remesh_voxel_size = size; ob.data.use_remesh_fix_poles = False
    bpy.ops.object.voxel_remesh()
    return _arrays(ob)


def symmetrise(v, f, tol=2e-3):
    """Mirror the +x half onto -x. Only for a monster whose spec says symmetric."""
    ob = _obj(v, f)
    bpy.ops.object.mode_set(mode="EDIT"); bpy.ops.mesh.select_all(action="SELECT")
    bpy.ops.mesh.remove_doubles(threshold=1e-4); bpy.ops.mesh.symmetrize(direction="POSITIVE_X", threshold=tol)
    bpy.ops.object.mode_set(mode="OBJECT")
    return _arrays(ob)


def decimate(v, f, tris, symmetric=False, tries=4):
    """Collapse-decimate to at most `tris` triangles (the ratio is corrected until it fits). Mirrored topology only on request."""
    for _ in range(tries):
        if len(f) <= tris:
            break
        ob = _obj(v, f)
        d = ob.modifiers.new("dec", "DECIMATE"); d.ratio = min(1.0, 0.99 * tris / len(f))
        d.use_symmetry = symmetric; d.symmetry_axis = "X"
        bpy.ops.object.modifier_apply(modifier="dec")
        v, f = _arrays(ob)
    return v, f


def smart_uv(v, f, angle=1.15, margin=0.003):
    """One atlas by Smart UV Project; returns uv per face corner (n, 3, 2) in the order of f."""
    ob = _obj(v, f)
    bpy.ops.object.mode_set(mode="EDIT"); bpy.ops.mesh.select_all(action="SELECT")
    bpy.ops.uv.smart_project(angle_limit=angle, island_margin=margin, area_weight=0.0, scale_to_bounds=True)
    bpy.ops.uv.pack_islands(margin=margin, rotate=True)
    bpy.ops.object.mode_set(mode="OBJECT")
    me = ob.data; me.calc_loop_triangles()
    uv = np.empty(len(me.uv_layers[0].data) * 2, np.float32); me.uv_layers[0].data.foreach_get("uv", uv)
    loops = np.empty(len(me.loop_triangles) * 3, np.int32); me.loop_triangles.foreach_get("loops", loops)
    out = uv.reshape(-1, 2)[loops].reshape(-1, 3, 2)
    bpy.data.objects.remove(ob); bpy.data.meshes.remove(me)
    return out


def graft_part(bv, bf, pv, pf, region, voxel, high=None):
    """Graft a re-generated part (head, hand, ...), already placed in body space, onto the body at `region`
    (meshmath.default_region): the part is morphed onto the body's outline around the region's axis (bilinear, smoothed ratio
    grid), both are cut flat and capped, joined and voxel-fused, and the seam band is Laplacian-smoothed. Returns (verts, faces, high): `high` (a full-resolution (verts, faces) of the same body) gets the same
body cut and the same morphed, cut part, joined unfused, so the bake source matches the game mesh but for density."""
    o, R = np.asarray(region["origin"], float), mm.frame(region["origin"], region["axis"])
    loc = lambda x: (x - o) @ R.T
    h0, dz, na = region["h_start"], region["dz"], region["na"]
    nz = int(np.ceil((region["h_end"] - h0) / dz)) + 1
    Rb = mm.outline(loc(bv), h0, dz, nz, na, region["reach_body"])
    Rp = mm.outline(loc(pv), h0, dz, nz, na, region["reach_part"])
    top = int(round((region["body_cut"] - dz - h0) / dz))      # the body's outline is held from just under its cut
    ratio = mm.ratio_grid(Rb, Rp, top, region["inset"], region["sigma"])
    pv = mm.morph_part(loc(pv), ratio, h0, dz, region["h_full"], region["h_end"]) @ R + o
    n = R[2]                                                   # the axis in world space
    bv, bf = capped_bisect(bv, bf, o + n * region["body_cut"], n, False, region["reach_body"])
    pv, pf = capped_bisect(pv, pf, o + n * region["part_cut"], n, True)
    if high is not None:
        high = mm.join(capped_bisect(*high, o + n * region["body_cut"], n, False, region["reach_body"]), (pv, pf))
    v, f = voxel_remesh(*mm.join((bv, bf), (pv, pf)), voxel)
    ob = _obj(v, f)
    h = loc(v)[:, 2]; r = np.hypot(*loc(v)[:, :2].T)
    lo, hi = region["seam"]
    w = np.clip(np.minimum(h - lo, hi - h) / region["seam_fade"], 0, 1) * (r < region["reach_body"])
    vg = ob.vertex_groups.new(name="seam")
    for i in np.nonzero(w > 0)[0]:
        vg.add([int(i)], float(w[i]), "REPLACE")
    m = ob.modifiers.new("seam", "LAPLACIANSMOOTH")
    m.vertex_group = "seam"; m.iterations = 25; m.lambda_factor = 0.8; m.use_volume_preserve = True
    bpy.ops.object.modifier_apply(modifier="seam")
    return (*_arrays(ob), high)


def refine(spec):
    """The whole step on a spec dict (module docstring). Returns (verts, faces, uv, gate numbers)."""
    H = float(spec["height"])
    src = spec["body"]
    if src.endswith(".glb"):
        v, f = mm.read_glb(src)
        v = mm.normalise(v, H, spec.get("forward", "+z"), spec.get("offset", (0, 0)))
    else:
        z = np.load(src); v, f = z["verts"].astype(np.float64), z["faces"]
        v = v * (H / v[:, 2].max())
    voxel = float(spec.get("voxel", H / 1000))
    budget = spec["tris"]
    budget = len(np.load(budget)["tris"]) if isinstance(budget, str) else int(budget)
    nk = spec.get("neck", {})
    global HIGH
    HIGH = (v.copy(), f.copy())     # the bake source: the generated surface, cut and grafted like the game mesh below
    if spec.get("parts"):
        for p in spec["parts"]:
            reg = mm.default_region(v, p.get("region"), **{k: nk[k] for k in ("lo", "hi") if k in nk})
            z = np.load(p["file"])
            v, f, HIGH = graft_part(v, f, z["verts"].astype(np.float64), z["faces"], reg, voxel, HIGH)
    else:
        v, f = voxel_remesh(v, f, voxel)
    v, f = mm.drop_islands(v, f)
    if spec.get("symmetric"):
        v, f = symmetrise(v, f)
    v, f = decimate(v, f, budget, bool(spec.get("symmetric")))
    v, f = mm.drop_islands(v, f)
    return v, f, smart_uv(v, f), mm.gate(v, f, budget, spec.get("min_floor", 0.0))


if __name__ == "__main__":
    a = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    if len(a) != 3 or a[0] != "refine":
        raise SystemExit(__doc__)
    bpy.ops.wm.read_factory_settings(use_empty=True)
    v, f, uv, g = refine(json.load(open(a[1])))
    np.savez(a[2], verts=v.astype(np.float32), faces=f, uv=uv)
    np.savez(a[2][:-4] + "_high.npz", verts=HIGH[0].astype(np.float32), faces=HIGH[1])
    print("GATE", json.dumps(g))
    sys.exit(0 if g["ok"] else 1)
