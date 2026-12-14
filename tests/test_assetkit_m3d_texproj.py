"""assetkit.monster3d.texproj on a synthetic cube: camera auto-alignment, the z-buffer depth test, the per-texel projection
and the paint-out. Numpy only; no game files, no Blender."""
import sys
import unittest
from pathlib import Path

try:
    import numpy as np, scipy  # noqa: E401,F401
    from PIL import Image  # noqa: F401
    import skimage  # noqa: F401
except ImportError as _e:
    raise unittest.SkipTest("texproj needs numpy, Pillow, scipy, scikit-image: %s" % _e)

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from assetkit.monster3d import texproj as tp  # noqa: E402


def box(lo, hi):
    """Vertices and triangles of an axis-aligned box."""
    x0, y0, z0 = lo
    x1, y1, z1 = hi
    v = np.array([[x, y, z] for z in (z0, z1) for y in (y0, y1) for x in (x0, x1)], float)
    f = [(0, 1, 3, 2), (4, 6, 7, 5), (0, 4, 5, 1), (2, 3, 7, 6), (0, 2, 6, 4), (1, 5, 7, 3)]
    return v, np.array([t for q in f for t in ((q[0], q[1], q[2]), (q[0], q[2], q[3]))])


def render_mask(verts, tris, dirname, cam, shape):
    return np.isfinite(tp.zbuffer(verts, tris, dirname, cam, shape))


class TexProj(unittest.TestCase):
    def test_small_sheet_fit_is_tighter_than_the_old_4px_grid(self):
        v, t = box((-1, -0.5, 0), (1, 0.5, 3))
        want = {"ppu": 50.0, "cx": 100.0, "feet": 190.0}      # figure 150 px of a 200 px sheet: 1 % is 1.5 px
        m = render_mask(v, t, "front", want, (200, 200))
        got = tp.fit_view(v, m, "front", t)
        self.assertLessEqual(abs(got["cx"] - 100.0), 1.5)
        self.assertLessEqual(abs(got["feet"] - 190.0), 1.5)
        shifted = tp.fit_view(v, np.roll(m, 3, axis=1), "front", t)   # 3 px = 2 % of the figure, over the tolerance
        self.assertAlmostEqual(shifted["cx"], 103.0, delta=1.5)

    def test_fit_recovers_camera(self):
        v, t = box((-1, -0.5, 0), (1, 0.5, 3))            # 2 wide, 1 deep, 3 tall
        want = {"ppu": 80.0, "cx": 150.0, "feet": 290.0}
        m = render_mask(v, t, "front", want, (300, 300))
        got = tp.fit_view(v, m, "front", t)
        self.assertAlmostEqual(got["ppu"], want["ppu"], delta=1.5)
        self.assertAlmostEqual(got["cx"], want["cx"], delta=2)
        self.assertAlmostEqual(got["feet"], want["feet"], delta=2)
        self.assertGreater(got["iou"], 0.9)

    def test_fit_side_view_ignores_inset(self):
        v, t = box((-1, -0.5, 0), (1, 0.5, 3))
        cam = {"ppu": 60.0, "cx": 120.0, "feet": 250.0}
        m = render_mask(v, t, "left", cam, (300, 300))
        m[5:30, 200:230] = True                            # a stray inset on the sheet
        im = np.where(m[..., None], 200, 40).astype(np.uint8).repeat(3, 2)
        got = tp.fit_view(v, tp.sheet_mask(im), "left", t)
        self.assertAlmostEqual(got["ppu"], 60.0, delta=1.5)
        self.assertAlmostEqual(got["cx"], 120.0, delta=2)

    def test_fit_multistart_wrong_start(self):
        # a tall thin crest on the sheet that the mesh lacks: the height-only start is 20% off, the other starts recover
        v, t = box((-1, -0.5, 0), (1, 0.5, 3))
        cam = {"ppu": 70.0, "cx": 140.0, "feet": 260.0}
        m = render_mask(v, t, "back", cam, (300, 300))
        m[40:55, 135:145] = True
        got = tp.fit_view(v, m, "back", t)
        self.assertGreater(got["iou"], 0.85)
        self.assertAlmostEqual(got["ppu"], 70.0, delta=4)

    def test_yaw_view_fits_either_sign(self):
        v, t = box((-1, -0.3, 0), (1, 0.3, 3))
        v2, t2 = box((0.3, -1.5, 1), (0.7, -0.3, 1.6))             # a snout to one side: not mirror-symmetric
        v, t = np.vstack([v, v2]), np.vstack([t, t2 + len(v)])
        cam = {"ppu": 60.0, "cx": 150.0, "feet": 250.0, "yaw": -30.0}
        m = render_mask(v, t, "front", cam, (300, 300))
        got = tp.fit_view(v, m, "front", t, yaw=30.0)
        self.assertGreater(got["iou"], 0.9)
        self.assertAlmostEqual(got["yaw"], -30.0, delta=4)

    def test_weak_view_is_not_projected_and_part_box_limits_fit(self):
        v, t = box((-1, -1, 0), (1, 1, 2))
        cam = {"ppu": 50.0, "cx": 100.0, "feet": 150.0}
        m = render_mask(v, t, "front", cam, (160, 200))
        m[:, 100:] = False                                       # half a figure: cannot overlap >= 0.85
        im = np.where(m[..., None], 200, 30).astype(np.uint8).repeat(3, 2)
        prep = {"pos": np.array([[[0, -1, 1]]], float), "nrm": np.array([[[0, -1, 0]]], float),
                "cov": np.ones((1, 1), bool), "verts": v, "tris": t}
        _, ws, rep = tp.project(prep, [{"name": "f", "dir": "front", "image": (im, m)}])
        self.assertFalse(rep[0]["used"])
        self.assertEqual(float(ws.max()), 0.0)
        pv = tp.box_test({"z": [1.5, 3]}, v)
        self.assertEqual(int(pv.sum()), 4)

    def test_thin_class_and_marks(self):
        alb = np.full((1, 2, 3), 0.5, np.float32)
        thick = np.array([[0.05, 0.9]], np.float32)
        spec = {"classes": {"claw": {"thick": [0, 0.2], "rough": 0.3}}}
        m = tp.class_masks(spec, alb, np.zeros((1, 2, 3)), np.ones((1, 2), bool), thick)["claw"]
        self.assertGreater(m[0, 0], m[0, 1])
        import tempfile
        v, t = box((-1, -1, 0), (1, 1, 2))
        cam = {"ppu": 50.0, "cx": 100.0, "feet": 150.0}
        mk = render_mask(v, t, "front", cam, (160, 200))
        im = np.where(mk[..., None], 100, 30).astype(np.uint8).repeat(3, 2)
        rgba = np.zeros((160, 200, 4), np.uint8); rgba[..., 0] = 255; rgba[..., 3] = 255
        with tempfile.TemporaryDirectory() as d:
            Image.fromarray(rgba).save(Path(d) / "mark.png")
            prep = {"pos": np.array([[[0, -1, 1]]], float), "nrm": np.array([[[0, -1, 0]]], float),
                    "cov": np.ones((1, 1), bool), "verts": v, "tris": t}
            alb, ws, rep = tp.project(prep, [{"name": "f", "dir": "front", "image": (im, mk)},
                                            {"name": "m", "dir": "front", "mark": True, "like": "f", "file": str(Path(d) / "mark.png")}])
        self.assertGreater(alb[0, 0, 0], 0.9)
        self.assertLess(alb[0, 0, 1], 0.1)

    def test_overlap_rejects_misregistration_but_not_a_curled_tail(self):
        from PIL import ImageDraw

        def fig(tail_dx=0, dx=0, scale=1.0):
            """An A-pose figure (diagonal arms and legs, a tail) 340 px tall, scaled about its feet and shifted."""
            im = Image.new("L", (300, 400)); d = ImageDraw.Draw(im)
            T = lambda pts: [(150 + dx + (x - 150) * scale, 360 - (360 - y) * scale) for x, y in pts]   # noqa: E731
            d.ellipse([T([(135, 20)])[0], T([(165, 60)])[0]], fill=255)                              # head
            d.polygon(T([(120, 60), (180, 60), (170, 190), (130, 190)]), fill=255)                   # torso
            d.polygon(T([(120, 62), (180, 62), (255, 170), (235, 180)]), fill=255)                   # arms, out and down
            d.polygon(T([(120, 62), (180, 62), (45, 170), (65, 180)]), fill=255)
            d.polygon(T([(130, 185), (150, 185), (110, 358), (80, 358)]), fill=255)                  # legs, apart
            d.polygon(T([(150, 185), (170, 185), (220, 358), (190, 358)]), fill=255)
            d.polygon(T([(150, 185), (165, 185), (170 + tail_dx, 300), (160 + tail_dx, 300)]), fill=255)   # tail
            return np.asarray(im) > 0
        ref = fig()
        self.assertGreater(tp.overlap(fig(), ref), 0.99)
        self.assertGreater(tp.overlap(fig(tail_dx=-10), ref), 0.85)                 # tail curled differently, within tolerance
        self.assertLess(tp.overlap(fig(dx=17), ref), 0.85)                          # 5 % of the height sideways
        self.assertLess(tp.overlap(fig(scale=1.10), ref), 0.85)                     # 10 % scale error

    def test_depth_test(self):
        big, bt = box((-1, -1, 0), (1, 1, 2))
        small, st = box((-0.3, -1.6, 0.5), (0.3, -1.1, 1.0))      # a block in front of the big box's -y face
        verts = np.vstack([big, small])
        tris = np.vstack([bt, st + len(big)])
        cam = {"ppu": 50.0, "cx": 100.0, "feet": 150.0}
        D = tp.zbuffer(verts, tris, "front", cam, (160, 200))
        x, y, z = tp.pixels(np.array([[0.0, -1.0, 0.75], [0.0, -1.6, 0.75], [0.7, -1.0, 0.75]]), "front", cam)
        ix, iy = np.round(x).astype(int), np.round(y).astype(int)
        self.assertLess(D[iy[0], ix[0]], z[0] - 0.4)              # the big face behind the block is hidden by it
        self.assertAlmostEqual(float(D[iy[1], ix[1]]), float(z[1]), delta=0.03)   # the block's own face is the front
        self.assertAlmostEqual(float(D[iy[2], ix[2]]), float(z[2]), delta=0.03)   # unoccluded big face is visible

    def test_projection_picks_the_seeing_view(self):
        v, t = box((-1, -1, 0), (1, 1, 2))
        cam = {"ppu": 50.0, "cx": 100.0, "feet": 150.0}
        cols = {"front": (255, 0, 0), "back": (0, 255, 0)}
        views = []
        for name in ("front", "back"):
            m = render_mask(v, t, name, cam, (160, 200))
            im = np.full((160, 200, 3), 30, np.uint8)
            im[m] = cols[name]
            views.append({"name": name, "dir": name, "image": (im, m)})
        pos = np.array([[[0, -1, 1], [0, 1, 1], [0, 0, 2]]], float)     # -y face, +y face, top (neither view sees it)
        nrm = np.array([[[0, -1, 0], [0, 1, 0], [0, 0, 1]]], float)
        alb, ws, _ = tp.project({"pos": pos, "nrm": nrm, "cov": np.ones((1, 3), bool), "verts": v, "tris": t}, views)
        self.assertGreater(ws[0, 0], 0.5)
        self.assertGreater(ws[0, 1], 0.5)
        self.assertLess(ws[0, 2], 0.02)
        # the front view looks along +y and sees the -y face (red); the back view sees the +y face (green)
        self.assertGreater(alb[0, 0, 0], 0.9)
        self.assertLess(alb[0, 0, 1], 0.1)
        self.assertGreater(alb[0, 1, 1], 0.9)
        self.assertLess(alb[0, 1, 0], 0.1)

    def test_paint_out_and_classes(self):
        im = np.full((40, 40, 3), (40, 60, 160), np.uint8)
        im[10:14, 10:14] = (230, 20, 20)                         # a red mark on blue
        out = tp.paint_out(im, [{"h": [[0, 9], [160, 179]], "s": [70, 255], "v": [50, 255]}])
        self.assertLess(abs(int(out[12, 12, 0]) - 40), 25)
        self.assertEqual(tuple(out[30, 30]), (40, 60, 160))
        alb = np.zeros((2, 2, 3), np.float32)
        alb[0] = (0.2, 0.2, 0.9)
        alb[1] = (0.9, 0.2, 0.2)
        pos = np.zeros((2, 2, 3))
        pos[:, 1, 2] = 9
        spec = {"rough": 0.6, "classes": {"glow": {"hsv": {"h": [[100, 130]], "s": [90, 255], "v": [160, 255]},
                                                    "box": {"z": [-1, 5]}, "rough": 0.3}}}
        m = tp.class_masks(spec, alb, pos, np.ones((2, 2), bool))["glow"]
        self.assertGreater(m[0, 0], m[1, 0])                     # blue, and low
        self.assertGreater(m[0, 0], m[0, 1])
        rough, _ = tp.rough_metal(spec, {"glow": np.ones((2, 2), np.float32)}, (2, 2))
        self.assertAlmostEqual(float(rough[0, 0]), 0.3, places=5)



class BakeArgs(unittest.TestCase):
    def test_high_npz_cage_and_ray_reach_the_blender_bake(self):
        import tempfile
        from assetkit.monster3d import texproj
        with tempfile.TemporaryDirectory() as d:
            (Path(d) / "refine").mkdir()
            (Path(d) / "refine" / "body_high.npz").write_bytes(b"x")
            a = texproj.bake_args({"high_npz": "refine/body_high.npz", "cage": 0.04, "ray": 0.1}, d)
            self.assertEqual(a, ["--high-npz", str(Path(d) / "refine" / "body_high.npz"), "--cage", "0.04", "--ray", "0.1"])
            self.assertEqual(texproj.bake_args({"high": "HI", "high_npz": "x.npz"}, d), ["--high", "HI"])
            self.assertEqual(texproj.bake_args({}, d), [])
            with self.assertRaises(FileNotFoundError):
                texproj.bake_args({"high_npz": "missing.npz"}, d)


MASTER = r"""
import bpy, sys, numpy as np
d = sys.argv[sys.argv.index("--") + 1]
bpy.ops.wm.read_factory_settings(use_empty=True)
bpy.ops.mesh.primitive_uv_sphere_add(segments=32, ring_count=16, radius=1)
lo = bpy.context.object
c = bpy.data.collections.new("LOD0"); bpy.context.scene.collection.children.link(c)
bpy.context.scene.collection.objects.unlink(lo); c.objects.link(lo)
bpy.ops.object.mode_set(mode="EDIT"); bpy.ops.mesh.select_all(action="SELECT"); bpy.ops.uv.smart_project()
bpy.ops.object.mode_set(mode="OBJECT")
for i in range(2):
    m = bpy.data.materials.new("set%d" % i); m.use_nodes = True; lo.data.materials.append(m)
for p in lo.data.polygons:
    p.material_index = int(p.center.z > 0); p.use_smooth = True
im = bpy.data.images.new("r1", 16, 16); im.colorspace_settings.name = "Non-Color"; im.pixels.foreach_set([0.3] * 1024); im.pack()
m1 = lo.data.materials[1]; n = m1.node_tree.nodes.new("ShaderNodeTexImage"); n.image = im
m1.node_tree.links.new(n.outputs["Color"], m1.node_tree.nodes["Principled BSDF"].inputs["Roughness"])
bpy.ops.mesh.primitive_uv_sphere_add(segments=96, ring_count=48, radius=1.01)
hi = bpy.context.object; hi.data.calc_loop_triangles()
v = np.array([x.co[:] for x in hi.data.vertices]); f = np.array([t.vertices[:] for t in hi.data.loop_triangles])
np.savez(d + "/high.npz", verts=v, faces=f)
bpy.data.objects.remove(hi)
bpy.ops.wm.save_as_mainfile(filepath=d + "/master.blend")
"""


def blender_exe():
    import os
    import shutil
    b = os.environ.get("ASSETKIT_M3D_BLENDER") or shutil.which("blender")
    return b if b and Path(b).is_file() else None


@unittest.skipUnless(blender_exe(), "no Blender (set ASSETKIT_M3D_BLENDER or put blender on PATH)")
class BakePerSet(unittest.TestCase):
    def test_each_texture_set_gets_its_own_high_poly_bake(self):
        import subprocess
        import tempfile
        script = Path(__file__).resolve().parents[1] / "assetkit" / "monster3d" / "blender" / "texture_bl.py"
        with tempfile.TemporaryDirectory() as d:
            (Path(d) / "mk.py").write_text(MASTER)
            for name, v in (("albedo", 128), ("roughness", 204), ("metal", 0)):     # set 0's maps, as texproj writes them
                Image.fromarray(np.full((64, 64), v, np.uint8)).save(Path(d) / (name + ".png"))
            run = lambda *a: subprocess.run([blender_exe(), "-b", *a], capture_output=True, text=True, timeout=600)
            r = run("--factory-startup", "-noaudio", "--python", str(Path(d) / "mk.py"), "--", d)
            self.assertTrue((Path(d) / "master.blend").is_file(), r.stdout[-2000:] + r.stderr[-2000:])
            r = run(str(Path(d) / "master.blend"), "-noaudio", "--python", str(script), "--", "apply", d, "--size", "128",
                    "--high-npz", str(Path(d) / "high.npz"))
            self.assertIn("APPLY", r.stdout, r.stdout[-2000:] + r.stderr[-2000:])
            px = {f: np.asarray(Image.open(Path(d) / f).convert("RGB"), float) / 255
                  for f in ("normal.png", "set1_normal.png", "orm.png", "set1_orm.png")}
        for f in ("normal.png", "set1_normal.png"):            # a baked tangent normal map: mostly straight out (blue)
            self.assertGreater(np.median(px[f][..., 2]), 0.9, f)
        for f, rough in (("orm.png", 0.8), ("set1_orm.png", 0.3)):  # set 0 from roughness.png, set 1 from its material
            self.assertGreater(px[f][..., 0].mean(), 0.5, f)    # AO from the high-poly: not near-black
            self.assertAlmostEqual(float(np.median(px[f][..., 1])), rough, delta=0.02, msg=f)


if __name__ == "__main__":
    unittest.main()
