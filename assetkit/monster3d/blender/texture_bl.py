"""Blender side of the concept projection (assetkit.monster3d.texproj): what the projection needs from the master, and the
projected maps put back into it.

  blender -b <master.blend> -noaudio --python texture_bl.py -- prep  <prep.npz> [--size 2048] [--object NAME]
  blender -b <master.blend> -noaudio --python texture_bl.py -- apply <dir with albedo.png, roughness.png, metal.png> [--size 2048] [--object NAME] [--high NAME]
        [--high-npz refine/body_high.npz] [--cage 0.06] [--ray 0.12]
  blender -b <master.blend> -noaudio --python texture_bl.py -- look  <look.png> [--object NAME] [--dirs front:0:1,back:0:-1,...]
  blender -b <master.blend> -noaudio --python texture_bl.py -- uv    <body.npz> [--object NAME]

uv     puts refine's UVs (body.npz `uv`, per face corner in face order) on LOD0, which must hold the same faces (rig_bl.py's
       skinned mesh.npz), adds a material when it has none, and saves the master: what prep and apply need.

prep   writes pos, nrm, cov (the rest-pose surface position and normal of every texel of LOD0's UVs, baked with Cycles;
       one UV square: a multi-set mesh whose sets overlap in UV uses texproj.py prep, per set)
       and verts, tris (LOD0 in rest pose) for the numpy depth test, and thick: how far an inward ray from each texel
       travels before it leaves the body (capped at a tenth of the body's height), so thin parts (claws, spikes, horns) can be
       told from the bulk.
apply  bakes the tangent normal map and ambient occlusion from the HIGH mesh (AO from LOD0 itself when there is none), packs orm.png
       (R occlusion, G roughness, B metal), per texture set (LOD0 material i; set i>0 reads and writes set<i>_<kind>.png,
       its roughness and metal falling back to the images its material has), and points the master's Base Color / Normal / Roughness / Metallic images at the
       new files; orm.png also sits in the material on an unlinked image node named "orm", which author_bl.py export finds.
       The images are found by following the material's links, so a re-bake that made `.001` copies still lands on the right node.
look   renders the master (EEVEE, flat light) for the colour match against the concept sheets: the front view to <look.png>,
       and with --dirs one render per `name:dx:dy` (the direction the camera looks along) to <look>_<name>.png.
LOD0 is the mesh in collection LOD0 (or --object), HIGH the mesh in collection HIGH (or --high), or with --high-npz the
refine phase's high-poly (verts, faces, in LOD0's rest frame). --cage is the bake's cage extrusion and --ray its max ray
distance (Blender units, defaults 0.06 and 0.12): raise them when the bake shows holes, lower them when a part picks up
another's surface (a hand baking the thigh behind it).
"""
import sys
import time
from pathlib import Path

import bpy
import numpy as np
from mathutils import Vector
from mathutils.bvhtree import BVHTree

A = sys.argv[sys.argv.index("--") + 1:]


def opt(name, default=None):
    return A[A.index(name) + 1] if name in A else default


SIZE = int(opt("--size", 2048))
sc = bpy.context.scene


def mesh_of(name, coll):
    if name:
        return bpy.data.objects[name]
    c = bpy.data.collections.get(coll)
    return next((o for o in c.objects if o.type == "MESH"), None) if c else None


lo = mesh_of(opt("--object"), "LOD0")
rig = bpy.data.objects.get("rig")


def rest_pose():
    if rig:
        if rig.animation_data:
            rig.animation_data.action = None
        for pb in rig.pose.bones:
            pb.matrix_basis.identity()
    bpy.context.view_layer.update()


def gpu():
    sc.render.engine = "CYCLES"
    try:
        p = bpy.context.preferences.addons["cycles"].preferences
        p.compute_device_type = "OPTIX"; p.get_devices()
        for d in p.devices:
            d.use = True
        sc.cycles.device = "GPU"
    except Exception as e:  # noqa: BLE001
        print("bake on CPU:", e)


def principled(mat):
    return next(n for n in mat.node_tree.nodes if n.type == "BSDF_PRINCIPLED")


def image_node(mat, socket):
    """The Image Texture node feeding a Principled input (through a Normal Map node), whatever the image is called."""
    links = principled(mat).inputs[socket].links
    if not links:
        return None
    n = links[0].from_node
    if n.type == "NORMAL_MAP" and n.inputs["Color"].links:
        n = n.inputs["Color"].links[0].from_node
    return n if n.type == "TEX_IMAGE" else None


def set_image(mat, socket, path, noncolor):
    """Point the node on `socket` at `path` (adding node and link when the material has none)."""
    n = image_node(mat, socket)
    nt = mat.node_tree
    if n is None:
        n = nt.nodes.new("ShaderNodeTexImage")
        tgt = principled(mat).inputs[socket]
        if socket == "Normal":
            nm = nt.nodes.new("ShaderNodeNormalMap"); nt.links.new(n.outputs["Color"], nm.inputs["Color"])
            nt.links.new(nm.outputs["Normal"], tgt)
        else:
            nt.links.new(n.outputs["Color"], tgt)
    im = bpy.data.images.load(str(path), check_existing=True)
    im.filepath = str(path); im.reload()
    im.colorspace_settings.name = "Non-Color" if noncolor else "sRGB"
    n.image = im
    return n


def cmd_prep(out):
    rest_pose()
    src = lo.data.materials[0] if lo.data.materials else None
    mat = bpy.data.materials.new("bakepos"); mat.use_nodes = True
    N, L = mat.node_tree.nodes, mat.node_tree.links
    N.clear()
    o = N.new("ShaderNodeOutputMaterial"); em = N.new("ShaderNodeEmission"); L.new(em.outputs[0], o.inputs["Surface"])
    geo = N.new("ShaderNodeNewGeometry"); img = N.new("ShaderNodeTexImage")
    lo.data.materials.clear(); lo.data.materials.append(mat)
    gpu(); sc.cycles.samples = 1
    bpy.ops.object.select_all(action="DESELECT"); lo.select_set(True); bpy.context.view_layer.objects.active = lo
    maps = {}
    for name, sock in (("pos", "Position"), ("nrm", "Normal")):
        im = bpy.data.images.new(name, SIZE, SIZE, alpha=True, float_buffer=True); im.colorspace_settings.name = "Non-Color"
        img.image = im; N.active = img; L.new(geo.outputs[sock], em.inputs["Color"])
        bpy.ops.object.bake(type="EMIT", margin=0)
        px = np.empty(SIZE * SIZE * 4, np.float32); im.pixels.foreach_get(px)
        maps[name] = px.reshape(SIZE, SIZE, 4)[..., :3]
    lo.data.materials.clear()
    if src:
        lo.data.materials.append(src)
    cov = np.linalg.norm(maps["nrm"], axis=2) > 0.5
    me = lo.evaluated_get(bpy.context.evaluated_depsgraph_get()).to_mesh()
    me.calc_loop_triangles()
    verts = np.array([lo.matrix_world @ v.co for v in me.vertices], np.float32)
    tris = np.array([t.vertices for t in me.loop_triangles], np.int32)
    height = float(np.ptp(verts[:, 2])); cap = 0.1 * height
    bvh = BVHTree.FromPolygons([tuple(v) for v in verts.tolist()], [tuple(t) for t in tris.tolist()])
    thick = np.full(cov.shape, cap, np.float32)
    t0 = time.time()
    ys, xs = np.nonzero(cov)
    P, Nn = maps["pos"][ys, xs].tolist(), (maps["nrm"][ys, xs] / np.linalg.norm(maps["nrm"][ys, xs], axis=1, keepdims=True)).tolist()
    off = 1e-4 * height
    for i, (p, n) in enumerate(zip(P, Nn)):                  # one ray per texel (the BVH is native; the loop is the cost)
        hit = bvh.ray_cast((p[0] - n[0] * off, p[1] - n[1] * off, p[2] - n[2] * off), (-n[0], -n[1], -n[2]), cap)
        if hit[0] is not None:
            thick[ys[i], xs[i]] = hit[3]
    print("thickness bake %.1f s for %d texels" % (time.time() - t0, len(P)))
    np.savez_compressed(out, pos=maps["pos"], nrm=maps["nrm"], cov=cov, verts=verts, tris=tris, thick=thick)
    print("PREP", out, int(cov.sum()), "texels", len(tris), "tris")


def bake_target(mat, name, noncolor):
    im = bpy.data.images.new(name, SIZE, SIZE, alpha=False)
    if noncolor:
        im.colorspace_settings.name = "Non-Color"
    n = mat.node_tree.nodes.new("ShaderNodeTexImage"); n.image = im
    for x in mat.node_tree.nodes:
        x.select = False
    n.select = True; mat.node_tree.nodes.active = n
    return n


def cmd_apply(d):
    d = Path(d)
    rest_pose()
    mats = [m for m in lo.data.materials if m]      # one texture set per material; set i>0's files are named set<i>_<kind>.png
    pre = lambda i: "set%d_" % i if i else ""
    hi = mesh_of(opt("--high"), "HIGH")
    if opt("--high-npz"):
        z = np.load(opt("--high-npz"))
        me = bpy.data.meshes.new("high"); me.from_pydata(z["verts"].tolist(), [], z["faces"].tolist()); me.update()
        hi = bpy.data.objects.new("high", me); sc.collection.objects.link(hi)
        for p in me.polygons:
            p.use_smooth = True
    gpu(); sc.cycles.samples = 16
    bpy.ops.object.select_all(action="DESELECT")
    s2a = dict(use_selected_to_active=True, cage_extrusion=float(opt("--cage", 0.06)), max_ray_distance=float(opt("--ray", 0.12)))

    def bake(kind, **kw):
        """One bake into a fresh image per material (Cycles writes each material's faces to its active image node);
        returns each set's pixels (SIZE*SIZE, 4) and removes the nodes."""
        nodes = [bake_target(m, "%s_bake_%d" % (kind.lower(), i), True) for i, m in enumerate(mats)]
        bpy.ops.object.bake(type=kind, margin=8, **kw)
        px = []
        for m, n in zip(mats, nodes):
            a = np.empty(SIZE * SIZE * 4, np.float32); n.image.pixels.foreach_get(a); px.append(a.reshape(-1, 4))
            m.node_tree.nodes.remove(n)
        return px

    normal = []
    if hi is not None:
        hi.hide_set(False); hi.hide_render = False
        hi.select_set(True); lo.select_set(True); bpy.context.view_layer.objects.active = lo
        for i, px in enumerate(bake("NORMAL", normal_space="TANGENT", **s2a)):
            # generated surfaces are two-sided sheets with mixed winding: a ray that hits a sheet's back bakes the normal
            # inverted (pointing into the surface, z < 0); a tangent normal never faces inward, so those texels are negated
            nv = px[:, :3] * 2 - 1; inv = nv[:, 2] < 0
            px[inv, :3] = (1 - nv[inv]) / 2
            print("BAKE normal set %d: %.1f%% texels faced inward, negated" % (i, 100 * inv.mean()))
            normal.append(save_png(px, d / (pre(i) + "normal.png")))
        aos = bake("AO", **s2a)                       # AO of the high-poly's surface, same cage and ray as the normal map
        hi.select_set(False); hi.hide_render = True; hi.hide_set(True)
        if opt("--high-npz"):                         # not kept in the master every later step loads
            bpy.data.objects.remove(hi); bpy.data.meshes.remove(me)
    else:
        bpy.ops.object.select_all(action="DESELECT"); lo.select_set(True); bpy.context.view_layer.objects.active = lo
        aos = bake("AO")

    def chan(i, kind, socket, flat):
        """Set i's roughness or metal: its own file in d, else the image its material already has, else flat."""
        f = d / (pre(i) + kind + ".png")
        n = image_node(mats[i], socket)
        if f.is_file():
            im = bpy.data.images.load(str(f))
        elif n is not None and n.image is not None:
            im = n.image.copy()
        else:
            return np.full((SIZE, SIZE), flat, np.float32)
        im.colorspace_settings.name = "Non-Color"
        if tuple(im.size) != (SIZE, SIZE):
            im.scale(SIZE, SIZE)
        a = np.empty(SIZE * SIZE * 4, np.float32); im.pixels.foreach_get(a)
        return a.reshape(SIZE, SIZE, 4)[..., 0]

    for i, mat in enumerate(mats):
        ao = aos[i].reshape(SIZE, SIZE, 4)[..., 0]
        # the bake leaves texels outside every chart black; mips blend them into chart edges and darken the whole model in game
        # shortcut: a fully occluded texel (exactly 0) also turns white, rare with 16 samples; use a chart mask if it shows
        ao = np.where(ao <= 0.0, 1.0, ao)
        px = np.ones((SIZE, SIZE, 4), np.float32)
        px[..., 0], px[..., 1], px[..., 2] = ao, chan(i, "roughness", "Roughness", 209 / 255), chan(i, "metal", "Metallic", 0.0)
        orm = save_png(px, d / (pre(i) + "orm.png"))
        for socket, kind in (("Base Color", "albedo"), ("Roughness", "roughness"), ("Metallic", "metal")):
            if (d / (pre(i) + kind + ".png")).is_file():
                set_image(mat, socket, d / (pre(i) + kind + ".png"), socket != "Base Color")
        on = next((x for x in mat.node_tree.nodes if x.name == "orm"), None) or mat.node_tree.nodes.new("ShaderNodeTexImage")
        on.name = on.label = "orm"
        on.image = bpy.data.images.load(str(orm), check_existing=True)
        on.image.reload(); on.image.colorspace_settings.name = "Non-Color"
        if normal:
            set_image(mat, "Normal", normal[i], True)
    bpy.ops.wm.save_mainfile()
    print("APPLY", d, len(mats), "texture set(s)")


def save_png(px, path):
    im = bpy.data.images.new(path.stem, SIZE, SIZE, alpha=False); im.colorspace_settings.name = "Non-Color"
    im.pixels.foreach_set(np.asarray(px, np.float32).ravel())
    im.filepath_raw = str(path); im.file_format = "PNG"; im.save()
    return path


def cmd_look(out):
    rest_pose()
    sc.render.engine = "BLENDER_EEVEE_NEXT"
    sc.render.film_transparent = False
    sc.world = bpy.data.worlds.new("look") if sc.world is None else sc.world
    sc.world.use_nodes = True
    bg = sc.world.node_tree.nodes["Background"]; bg.inputs[0].default_value = (0.5, 0.5, 0.5, 1); bg.inputs[1].default_value = 1.0
    sc.view_settings.view_transform = "Standard"
    objs = [o for o in bpy.data.objects if o.type == "MESH" and o.name == lo.name]
    for o in bpy.data.objects:
        if o.type == "MESH":
            o.hide_render = o not in objs
    pts = [lo.matrix_world @ Vector(c) for c in lo.bound_box]
    z0, z1 = min(p.z for p in pts), max(p.z for p in pts)
    cam = bpy.data.objects.new("lookcam", bpy.data.cameras.new("lookcam")); sc.collection.objects.link(cam)
    cam.data.type = "ORTHO"; cam.data.ortho_scale = (z1 - z0) * 1.15
    sc.camera = cam
    sc.render.resolution_x, sc.render.resolution_y = 1024, 1024
    # emission-style flat lighting: the albedo shown as it is
    mat = lo.data.materials[0]
    n = image_node(mat, "Base Color")
    em = mat.node_tree.nodes.new("ShaderNodeEmission"); mat.node_tree.links.new(n.outputs["Color"], em.inputs["Color"])
    outn = next(x for x in mat.node_tree.nodes if x.type == "OUTPUT_MATERIAL")
    mat.node_tree.links.new(em.outputs[0], outn.inputs["Surface"])
    sc.render.image_settings.file_format = "PNG"
    jobs = [(out, (0.0, 1.0))]                                  # the front view looks along +y
    for item in (opt("--dirs") or "").split(","):
        if item:
            nm, dx, dy = item.split(":")
            jobs.append((str(Path(out).with_name(Path(out).stem + "_" + nm + ".png")), (float(dx), float(dy))))
    for path, (dx, dy) in jobs:
        d = Vector((dx, dy, 0))
        cam.rotation_euler = d.to_track_quat("-Z", "Y").to_euler()
        cam.location = Vector((0, 0, (z0 + z1) / 2)) - d * 50
        sc.render.filepath = path
        bpy.ops.render.render(write_still=True)
        print("LOOK", path)       # not saved: the master keeps its Principled material


def cmd_uv(npz):
    uv = np.load(npz)["uv"].reshape(-1, 2).astype(np.float32)
    me = lo.data
    if len(me.loops) != len(uv):
        raise SystemExit("uv: %s has %d face corners, %s %d" % (lo.name, len(me.loops), npz, len(uv)))
    (me.uv_layers.active or me.uv_layers.new(name="UVMap")).data.foreach_set("uv", uv.ravel())
    if not me.materials:
        mat = bpy.data.materials.new("body"); mat.use_nodes = True; me.materials.append(mat)
    bpy.ops.wm.save_mainfile()
    print("UV", lo.name, len(uv), "corners")


{"prep": cmd_prep, "apply": cmd_apply, "look": cmd_look, "uv": cmd_uv}[A[0]](A[1])
