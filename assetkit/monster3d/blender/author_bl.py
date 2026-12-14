"""Blender side of the authored-monster route (assetkit.monster3d.author): one .blend master -> HD and classic art.

  blender -b --factory-startup -noaudio --python author_bl.py -- rig <rig.json> <master.blend>
  blender -b <master.blend> -noaudio --python author_bl.py -- export <out dir>
  blender -b <master.blend> -noaudio --python author_bl.py -- render <monster.json> <out dir> [--ss 2] [--only NU,A1]

The master holds:
- one armature object named "rig", made by `rig` from a D2R donor skeleton. Every bone keeps the donor's name and
  parent; its bind (the D2R bone matrix) is stored as an offset from the Blender bone ("d2r_offset"), so bones may point
  at their children for animating and may even be moved in edit mode (the export writes the moved bind).
- mesh objects in collections "LOD0".."LOD4" (LOD0 required; a missing lower LOD is made from LOD0 with Decimate), each
  skinned by vertex groups named after bones (top 4 kept), with materials whose node trees have image textures on Base
  Color, (optional) Normal Map and Roughness. Each material is a texture set of its own (its own albedo, normal and ORM
  maps; one triangle range of the mesh), as D2R's own monsters split body, armour and weapon;
- one action per D2R clip, named like the donor's clip (neutral, walk, attack1, skill1, gethit, death, dead, ...); the
  action's frame range is the clip, stretched to the mode's length (modes.json), so the HD clip and the classic frames
  come from the same motion;
- the armature's custom property "d2r_scale": game units per Blender unit (the unit's torso scale), default 1.

Axes: D2R is y-up with the monster facing +z; Blender is z-up with it facing -y. C maps D2R to Blender.

export writes: lod<k>.npz (pos, nrm, uv (v down), tris, bone_idx, weights, bones) in D2R bind space, bind.npz (bone
names, parents, bind world matrices (column vectors)), clip_<name>.npz (times at 60 Hz over [0, 1] of the action, per
bone local quaternions xyzw and positions), maps (albedo.png, normal.png, roughness.png, metal.png, orm.png when present) and export.json.

render writes <out>/<MODE>/d<dir>_f<frame>.png (RGBA) and render.json: the classic camera (orthographic, 30 degrees
down, `px_per_unit` 11.314 classic pixels per world unit: a sub-tile is 2 units and 32 px wide on its diagonal), the
anchor pixel (the unit's ground point), the 8 classic directions in D2's order (0 SW, 1 NW, 2 NE, 3 SE, 4 S, 5 W, 6 N,
7 E) and frame i of a mode at i / fps of its length.
"""
import json
import math
import sys
from pathlib import Path

import bpy
import numpy as np
from mathutils import Matrix

C = Matrix(((1, 0, 0, 0), (0, 0, -1, 0), (0, 1, 0, 0), (0, 0, 0, 1)))   # D2R (x, y, z) -> Blender (x, -z, y)
CI = C.inverted()
DIR_YAW = [-45, -135, 135, 45, 0, -90, 180, 90]      # classic direction index -> turn of the monster (degrees, about +z)
PX_PER_UNIT = 32 / (2 * math.sqrt(2))
LOD_RATIOS = [1.0, 0.5, 0.26, 0.15, 0.09]
SAMPLE_HZ = 60


def args():
    a = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    if not a:
        raise SystemExit(__doc__)
    return a


def opt(a, name, default):
    return a[a.index(name) + 1] if name in a else default


def mat(rows):
    return Matrix([list(r) for r in rows])


# --- rig -------------------------------------------------------------------------------------------------------------

def cmd_rig(a):
    """An armature from rig.json ({"bones": [{"name", "parent", "world" (4x4, column vectors)}], "scale"})."""
    rig = json.loads(Path(a[0]).read_text())
    bpy.ops.wm.read_factory_settings(use_empty=True)
    arm = bpy.data.armatures.new("rig")
    ob = bpy.data.objects.new("rig", arm)
    bpy.context.scene.collection.objects.link(ob)
    bpy.context.view_layer.objects.active = ob
    ob["d2r_scale"] = float(rig.get("scale", 1.0))
    ob["d2r_donor"] = rig.get("donor", "")
    bones = rig["bones"]
    W = [C @ mat(b["world"]) for b in bones]
    kids = {}
    for i, b in enumerate(bones):
        kids.setdefault(b["parent"], []).append(i)
    bpy.ops.object.mode_set(mode="EDIT")
    ebs = []
    for i, b in enumerate(bones):
        head = W[i].translation
        ch = [W[k].translation for k in kids.get(i, []) if (W[k].translation - head).length > 1e-3]
        if ch:
            tail = sum(ch, head * 0) / len(ch)
        else:   # a leaf: along its parent's direction, short
            p = b["parent"]
            d = (head - W[p].translation) if p >= 0 else None
            tail = head + (d.normalized() * 0.15 if d is not None and d.length > 1e-3 else W[i].to_3x3().col[1] * 0.15)
        eb = arm.edit_bones.new(b["name"])
        eb.head, eb.tail = head, tail
        if (eb.tail - eb.head).length < 1e-3:
            eb.tail = head + W[i].to_3x3().col[1] * 0.15
        eb.align_roll(W[i].to_3x3().col[2])
        ebs.append(eb)
    for i, b in enumerate(bones):
        if b["parent"] >= 0:
            ebs[i].parent = ebs[b["parent"]]
    bpy.ops.object.mode_set(mode="OBJECT")
    for i, b in enumerate(bones):
        bo = arm.bones[b["name"]]
        off = bo.matrix_local.inverted() @ W[i]
        bo["d2r_offset"] = [v for row in off for v in row]
        bo["d2r_index"] = i
    for c in ("LOD0", "LOD1", "LOD2", "LOD3", "LOD4"):
        bpy.context.scene.collection.children.link(bpy.data.collections.new(c))
    bpy.context.scene.render.fps = 25
    bpy.ops.wm.save_as_mainfile(filepath=str(Path(a[1]).resolve()))
    print("rig: %d bones -> %s" % (len(bones), a[1]))


# --- export ----------------------------------------------------------------------------------------------------------

def rig_object():
    ob = bpy.data.objects.get("rig")
    if ob is None or ob.type != "ARMATURE":
        raise SystemExit("the master has no armature named 'rig'")
    return ob


def offsets(ob):
    bones = sorted(ob.data.bones, key=lambda b: b["d2r_index"])
    return bones, [Matrix(np.array(b["d2r_offset"]).reshape(4, 4).tolist()) for b in bones]


def lod_meshes(k):
    col = bpy.data.collections.get("LOD%d" % k)
    return [o for o in (col.all_objects if col else []) if o.type == "MESH"]


def mesh_arrays(objs, ob, names, decimate=1.0):
    """One skinned mesh from objs, in D2R bind space, split at UV and normal seams; the last array is each triangle's
    material name ("" where its slot is empty)."""
    dg = bpy.context.evaluated_depsgraph_get()
    pos, nrm, uv, tris, bi, bw, mat = [], [], [], [], [], [], []
    base = 0
    index = {n: i for i, n in enumerate(names)}
    to_arm = ob.matrix_world.inverted()
    for o in objs:
        mods = []
        if decimate < 1.0:
            m = o.modifiers.new("lod_decimate", "DECIMATE")
            m.ratio = decimate
            mods.append(m)
        tri = o.modifiers.new("lod_tri", "TRIANGULATE")
        mods.append(tri)
        dg.update()
        ev = o.evaluated_get(dg)
        me = ev.to_mesh()
        nv, nl = len(me.vertices), len(me.loops)
        co = np.zeros(nv * 3)
        me.vertices.foreach_get("co", co)
        co = co.reshape(-1, 3)
        M = np.array(CI @ to_arm @ o.matrix_world)
        co = co @ M[:3, :3].T + M[:3, 3]
        cn = np.zeros(nl * 3)
        me.corner_normals.foreach_get("vector", cn)
        R = np.array((CI @ to_arm @ o.matrix_world).to_3x3().inverted().transposed())
        cn = cn.reshape(-1, 3) @ R.T
        cn /= np.linalg.norm(cn, axis=1, keepdims=True) + 1e-12
        lv = np.zeros(nl, int)
        me.loops.foreach_get("vertex_index", lv)
        if not me.uv_layers:
            raise SystemExit("%s has no UV map" % o.name)
        luv = np.zeros(nl * 2)
        me.uv_layers.active.data.foreach_get("uv", luv)
        luv = luv.reshape(-1, 2)
        me.calc_loop_triangles()
        lt = np.zeros(len(me.loop_triangles) * 3, int)
        me.loop_triangles.foreach_get("loops", lt)
        mi = np.zeros(len(me.loop_triangles), int)
        me.loop_triangles.foreach_get("material_index", mi)
        slots = [s.material.name if s.material else "" for s in o.material_slots] or [""]
        mat.append(np.array(slots, dtype=object)[np.minimum(mi, len(slots) - 1)])
        # weights per vertex: the original object's vertex group names -> bone indices
        gname = {g.index: g.name for g in o.vertex_groups}
        W4 = np.zeros((nv, 4))
        I4 = np.zeros((nv, 4), int)
        for v in me.vertices:
            ws = sorted(((g.weight, index[gname[g.group]]) for g in v.groups
                         if g.group in gname and gname[g.group] in index and g.weight > 0), reverse=True)[:4]
            if not ws:
                raise SystemExit("%s: vertex %d has no weight on a bone" % (o.name, v.index))
            s = sum(w for w, _ in ws)
            for j, (w, b) in enumerate(ws):
                W4[v.index, j], I4[v.index, j] = w / s, b
        # split: one output vertex per (vertex, uv, normal)
        key = np.c_[lv, np.round(luv, 5), np.round(cn, 3)]
        uniq, inv = np.unique(key, axis=0, return_inverse=True)
        inv = inv.ravel()
        first = np.zeros(len(uniq), int)
        first[inv[::-1]] = np.arange(nl)[::-1]
        pos.append(co[lv[first]])
        nrm.append(cn[first])
        uv.append(np.c_[luv[first, 0], 1 - luv[first, 1]])
        bi.append(I4[lv[first]])
        bw.append(W4[lv[first]])
        tris.append(inv[lt].reshape(-1, 3) + base)
        base += len(uniq)
        ev.to_mesh_clear()
        for m in mods:
            o.modifiers.remove(m)
    return (np.vstack(pos), np.vstack(nrm), np.vstack(uv), np.vstack(tris), np.vstack(bi), np.vstack(bw),
            np.concatenate(mat).astype(str))


def save_maps(objs, out, material=None, prefix=""):
    """The images on the first material's Base Color, Normal Map, Roughness and Metallic inputs, and its image node named "orm"
    (R occlusion, G roughness, B metal; texproj's apply writes it), as PNG named <prefix><kind>.png. With `material`, only
    that material's images."""
    found = {}
    for o in objs:
        for slot in o.material_slots:
            mt = slot.material
            if not (mt and mt.use_nodes) or (material is not None and mt.name != material):
                continue
            bsdf = next((n for n in mt.node_tree.nodes if n.type == "BSDF_PRINCIPLED"), None)
            if bsdf is None:
                continue
            for sock, kind in (("Base Color", "albedo"), ("Roughness", "roughness"), ("Normal", "normal"), ("Metallic", "metal")):
                links = bsdf.inputs[sock].links
                if not links:
                    continue
                n = links[0].from_node
                if n.type == "NORMAL_MAP" and n.inputs["Color"].links:
                    n = n.inputs["Color"].links[0].from_node
                if n.type == "TEX_IMAGE" and n.image and kind not in found:
                    img = n.image
                    path = Path(out) / (prefix + kind + ".png")
                    src = Path(bpy.path.abspath(img.filepath)) if img.filepath else None
                    if src and src.is_file():
                        path.write_bytes(src.read_bytes())
                    else:
                        img.save_render(str(path))
                    found[kind] = path.name
            on = mt.node_tree.nodes.get("orm")
            if on is not None and on.type == "TEX_IMAGE" and on.image and "orm" not in found:
                src = Path(bpy.path.abspath(on.image.filepath))
                if src.is_file():
                    (Path(out) / (prefix + "orm.png")).write_bytes(src.read_bytes())
                else:
                    on.image.save_render(str(Path(out) / (prefix + "orm.png")))
                found["orm"] = prefix + "orm.png"
    return found


def action_sampler(ob, act):
    ob.animation_data_create()
    ob.animation_data.action = act
    f0, f1 = act.frame_range
    return f0, f1


def pose_worlds(ob, bones, offs, frame):
    sc = bpy.context.scene
    fi = math.floor(frame)
    sc.frame_set(fi, subframe=frame - fi)
    return [CI @ ob.pose.bones[b.name].matrix @ off for b, off in zip(bones, offs)]


def cmd_export(a):
    out = Path(a[0])
    out.mkdir(parents=True, exist_ok=True)
    ob = rig_object()
    bones, offs = offsets(ob)
    names = [b.name for b in bones]
    parent = [names.index(b.parent.name) if b.parent else -1 for b in bones]
    bind = [CI @ b.matrix_local @ off for b, off in zip(bones, offs)]
    np.savez(out / "bind.npz", names=np.array(names), parent=np.array(parent), world=np.array([np.array(m) for m in bind]))
    ob.data.pose_position = "REST"
    lod0 = lod_meshes(0)
    if not lod0:
        raise SystemExit("collection LOD0 holds no mesh")
    report = {"bones": len(names), "scale": float(ob.get("d2r_scale", 1.0)), "lods": [], "clips": {}}
    materials = None
    for k in range(5):
        objs = lod_meshes(k) or lod0
        ratio = 1.0 if lod_meshes(k) else LOD_RATIOS[k]
        P, N, U, T, I, Wt, M = mesh_arrays(objs, ob, names, ratio)
        if materials is None:       # LOD0's materials in order of first use: texture set i is material i
            materials = list(dict.fromkeys(M.tolist()))
        if set(M.tolist()) - set(materials):
            raise SystemExit("lod %d uses materials LOD0 does not: %s" % (k, sorted(set(M.tolist()) - set(materials))))
        mi = np.array([materials.index(x) for x in M.tolist()], int)
        order = np.argsort(mi, kind="stable")       # one triangle range per material
        T, mi = T[order], mi[order]
        used = sorted(set(I[Wt > 0].ravel().tolist()))
        np.savez(out / ("lod%d.npz" % k), pos=P, nrm=N, uv=U, tris=T, bone_idx=I, weights=Wt, bones=np.array(names),
                 mat=mi, materials=np.array(materials))
        report["lods"].append({"lod": k, "vertices": len(P), "triangles": len(T), "bones_used": len(used),
                               "decimate": ratio, "bounds": [P.min(0).tolist(), P.max(0).tolist()]})
        print("lod %d: %d vertices, %d triangles" % (k, len(P), len(T)), flush=True)
    ob.data.pose_position = "POSE"
    report["maps"] = save_maps(lod0, out)
    if len(materials) > 1:      # several texture sets: each material's own maps, set<i>_<kind>.png
        report["sets"] = [{"material": mt, "maps": save_maps(lod0, out, mt, "set%d_" % i)} for i, mt in enumerate(materials)]
    for act in bpy.data.actions:
        f0, f1 = action_sampler(ob, act)
        n = max(2, int(round((f1 - f0) / bpy.context.scene.render.fps * SAMPLE_HZ)) + 1)
        ts = np.linspace(0.0, 1.0, n)
        Q, Pp = [], []
        for t in ts:
            Wd = pose_worlds(ob, bones, offs, f0 + t * (f1 - f0))
            loc = [Wd[i] if p < 0 else Wd[p].inverted() @ Wd[i] for i, p in enumerate(parent)]
            Q.append([[*m.to_quaternion()[1:], m.to_quaternion()[0]] for m in loc])
            Pp.append([list(m.translation) for m in loc])
        np.savez(out / ("clip_%s.npz" % act.name), times=ts, quat=np.array(Q), pos=np.array(Pp))
        report["clips"][act.name] = {"frames": [f0, f1], "samples": n}
    report["blender"] = bpy.app.version_string
    (out / "export.json").write_text(json.dumps(report, indent=1))
    print("export:", json.dumps({k: v for k, v in report.items() if k != "lods"}))


# --- render (classic frames) -----------------------------------------------------------------------------------------

def setup_render(ss, canvas, anchor, scale, light):
    sc = bpy.context.scene
    sc.render.engine = "BLENDER_EEVEE_NEXT" if "BLENDER_EEVEE_NEXT" in {e.identifier for e in
                                                                       bpy.types.RenderSettings.bl_rna.properties["engine"].enum_items} else "BLENDER_EEVEE"
    sc.render.film_transparent = True
    sc.render.resolution_x, sc.render.resolution_y = canvas[0] * ss, canvas[1] * ss
    sc.render.resolution_percentage = 100
    sc.render.image_settings.file_format = "PNG"
    sc.render.image_settings.color_mode = "RGBA"
    sc.view_settings.view_transform = "Standard"
    sc.view_settings.look = "None"
    cam_data = bpy.data.cameras.new("classic_cam")
    cam_data.type = "ORTHO"
    px = PX_PER_UNIT / scale            # classic pixels per Blender unit
    cam_data.ortho_scale = canvas[0] / px
    cam = bpy.data.objects.new("classic_cam", cam_data)
    sc.collection.objects.link(cam)
    el = math.radians(30)
    cam.rotation_euler = (math.pi / 2 - el, 0, 0)    # looking along +y, 30 degrees down
    # the ground point projects to `anchor`: shift the camera in its own plane
    R = cam.rotation_euler.to_matrix()
    right, up, fwd = R.col[0], R.col[1], -R.col[2]
    dx = (anchor[0] - canvas[0] / 2) / px
    dy = (canvas[1] / 2 - anchor[1]) / px
    cam.location = -fwd * 200 - right * dx - up * dy
    cam_data.clip_end = 1000
    sc.camera = cam
    if sc.world is None:
        sc.world = bpy.data.worlds.new("classic_world")
    sc.world.use_nodes = True
    bg = sc.world.node_tree.nodes.get("Background")
    bg.inputs["Color"].default_value = (*light.get("ambient_rgb", (1, 1, 1)), 1)
    bg.inputs["Strength"].default_value = float(light.get("ambient", 0.35))
    sun = bpy.data.objects.new("classic_key", bpy.data.lights.new("classic_key", "SUN"))
    sun.data.energy = float(light.get("key", 3.0))
    sun.rotation_euler = tuple(math.radians(x) for x in light.get("key_euler", (50, 0, -35)))
    sc.collection.objects.link(sun)
    return cam


def cmd_render(a):
    cfg = json.loads(Path(a[0]).read_text())
    modes, L = cfg["modes"], cfg.get("legacy", {})
    out = Path(a[1])
    ss = int(opt(a, "--ss", "2"))
    only = set(opt(a, "--only", "").split(",")) - {""}
    ob = rig_object()
    scale = float(ob.get("d2r_scale", 1.0))
    canvas, anchor = L.get("canvas", [256, 200]), L.get("anchor", [128, 170])
    setup_render(ss, canvas, anchor, scale, L.get("light", {}))
    for o in bpy.data.objects:          # render the master's LOD0 only
        if o.type == "MESH":
            o.hide_render = o not in lod_meshes(0)
    yaw0 = ob.rotation_euler.z
    info = {"px_per_unit": PX_PER_UNIT, "ss": ss, "canvas": canvas, "anchor": anchor, "dir_yaw": DIR_YAW, "modes": {}}
    for mode, m in modes.items():
        if only and mode not in only:
            continue
        act = bpy.data.actions.get(m["clip"])
        if act is None:
            raise SystemExit("no action %r for mode %s" % (m["clip"], mode))
        f0, f1 = action_sampler(ob, act)
        nf = int(m["frames"])
        fps = 25.0 * int(m["speed"]) / 256
        length = nf / fps
        dest = out / mode
        dest.mkdir(parents=True, exist_ok=True)
        for d, yaw in enumerate(DIR_YAW[:int(L.get("dirs", 8))]):
            ob.rotation_euler.z = yaw0 + math.radians(yaw)
            for i in range(nf):
                t = min(i / fps / length, 1.0) if nf > 1 else 0.0
                fr = f0 + t * (f1 - f0)
                fi = math.floor(fr)
                bpy.context.scene.frame_set(fi, subframe=fr - fi)
                bpy.context.scene.render.filepath = str(dest / ("d%d_f%02d.png" % (d, i)))
                bpy.ops.render.render(write_still=True)
        info["modes"][mode] = {"frames": nf, "fps": fps, "length": length, "action": [f0, f1]}
        print("render %s: %d dirs x %d frames" % (mode, len(DIR_YAW), nf), flush=True)
    ob.rotation_euler.z = yaw0
    old = out / "render.json"
    if only and old.exists():             # keep the modes an earlier run rendered with the same settings
        prev = json.loads(old.read_text())
        if any(prev.get(k) != info[k] for k in ("ss", "canvas", "anchor")):
            raise SystemExit("render.json was made with other ss/canvas/anchor: render every mode again")
        info["modes"] = {**prev["modes"], **info["modes"]}
    old.write_text(json.dumps(info, indent=1))


if __name__ == "__main__":
    a = args()
    {"rig": cmd_rig, "export": cmd_export, "render": cmd_render}[a[0]](a[1:])
