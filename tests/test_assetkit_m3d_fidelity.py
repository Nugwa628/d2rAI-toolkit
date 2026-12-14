"""assetkit.monster3d.fidelity: material calibration, albedo lift, luminance and head-check maths, bone hops, the
colour-bake guard; with Blender (ASSETKIT_M3D_BLENDER or `blender` on PATH) also islands, weights, grip and colbake."""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

try:
    import numpy as np
    from PIL import Image
except ImportError as _e:   # assetkit's own dependencies: pip install -r assetkit/requirements.txt
    raise unittest.SkipTest("assetkit.monster3d fidelity needs numpy and Pillow: %s" % _e)

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from assetkit.monster3d import fidelity as F  # noqa: E402

BL = ROOT / "assetkit" / "monster3d" / "blender"


def ref_of(alb, orm):
    return {"pooled": F.measure(alb, orm)}


class Calibration(unittest.TestCase):
    def test_measure_ranges(self):
        alb = np.full((4, 4, 3), 0.5, np.float32); alb[0, 0] = 0                    # one uncovered texel
        orm = np.dstack([np.full((4, 4), 0.8), np.full((4, 4), 0.7), np.zeros((4, 4)), np.ones((4, 4))]).astype(np.float32)
        orm[1, :, 2] = 1.0                                                          # a metal row
        m = F.measure(alb, orm)
        self.assertEqual(m["texels"], 15)
        self.assertAlmostEqual(m["albedo_L"]["p50"], 0.5, 2)
        self.assertAlmostEqual(m["occlusion"]["p50"], 0.8, 2)
        self.assertAlmostEqual(m["metal_share"], 4 / 15, 3)
        self.assertAlmostEqual(m["spec_alpha"]["p50"], 255, 0)

    def test_recalibrate_gates_metal_and_lifts(self):
        # reference: occlusion median 0.8, non-metal roughness p10 0.6, metal albedo L 0.45, specular 255
        ra = np.full((10, 10, 3), 0.3, np.float32); ra[:2] = 0.45
        ro = np.dstack([np.full((10, 10), 0.8), np.full((10, 10), 0.6), np.zeros((10, 10)), np.ones((10, 10))]).astype(np.float32)
        ro[:2, :, 2] = 1
        ref = ref_of(ra, ro)
        # candidate: left half light, right half dark; the generator marks everything metal; AO 0.5; roughness 0.2
        alb = np.full((8, 8, 3), 0.1, np.float32); alb[:, :4] = 0.5
        orm, used = F.recalibrate(alb, np.full((8, 8), 0.5, np.float32), np.full((8, 8), 0.2, np.float32),
                                  np.ones((8, 8), np.float32), ref)
        self.assertGreater(orm[0, 0, 2], 0.95)          # light + marked metal: metal
        self.assertLess(orm[0, 7, 2], 0.01)             # dark: dielectric, whatever the generator says
        self.assertAlmostEqual(orm[0, 7, 1], used["rough_floor"], 3)
        self.assertAlmostEqual(used["rough_floor"], 0.6, 2)
        self.assertAlmostEqual(float(np.median(orm[..., 0])), 0.8, 2)   # occlusion median lifted onto the reference's
        self.assertAlmostEqual(used["specular"], 1.0, 2)
        self.assertAlmostEqual(orm[0, 0, 1], 0.40, 3)   # metal at metal_rough

    def test_maps_of_different_sizes(self):
        # native sets can pair a 1024 albedo with a 512 ORM: measured texel by texel after resampling, not refused
        alb = np.full((8, 8, 3), 0.5, np.float32)
        orm = np.dstack([np.full((4, 4), 0.8), np.full((4, 4), 0.7), np.zeros((4, 4))]).astype(np.float32)
        m = F.measure(alb, orm)
        self.assertEqual(m["texels"], 64)
        self.assertAlmostEqual(m["roughness"]["p50"], 0.7, 2)
        out, _ = F.recalibrate(alb, np.full((4, 4), 0.5, np.float32), np.full((2, 2), 0.7, np.float32), np.zeros((16, 16), np.float32),
                               ref_of(alb, orm), occ_floor=0.5)
        self.assertEqual(out.shape, (8, 8, 3))

    def test_unbaked_ao_is_open(self):
        ref = ref_of(np.full((2, 2, 3), 0.3, np.float32), np.dstack([np.full((2, 2), 0.8)] * 2 + [np.zeros((2, 2))] * 2).astype(np.float32))
        orm, _ = F.recalibrate(np.full((2, 2, 3), 0.3, np.float32), np.zeros((2, 2), np.float32), np.full((2, 2), 0.7, np.float32),
                               np.zeros((2, 2), np.float32), ref, occ_floor=0.3)
        self.assertTrue(np.allclose(orm[..., 0], 1.0))

    def test_packing_diff(self):
        nat = {"kind": "nrm", "format": 61, "median_rgba": [255, 128, 0, 128]}
        self.assertEqual(F.packing_diff(dict(nat), nat), [])
        bad = F.packing_diff({"kind": "nrm", "format": 62, "median_rgba": [128, 128, 255, 255]}, nat)
        self.assertEqual(len(bad), 2)
        orm = {"kind": "orm", "format": 61, "median_rgba": [200, 180, 0, 255]}
        self.assertTrue(F.packing_diff(dict(orm, median_rgba=[200, 180, 0, 64]), orm))


class Lift(unittest.TestCase):
    def test_lift_caps_and_keeps_hue(self):
        c = np.array([[[0.2, 0.1, 0.05], [0.9, 0.5, 0.2], [1.0, 1.0, 1.0]]], np.float32)
        out = F.lift(c, 1.25)
        self.assertTrue(np.allclose(out[0, 0], c[0, 0] * 1.25))                    # below the knee: plain multiply
        self.assertLess(out.max(), 1.0)                                              # nothing clips
        self.assertAlmostEqual(out[0, 1, 1] / out[0, 1, 0], 0.5 / 0.9, 5)           # hue kept above the knee too

    def test_cli_keeps_base_and_does_not_compound(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "body_albedo.png"
            Image.fromarray(np.full((4, 4, 3), 100, np.uint8)).save(p)
            for _ in range(2):
                F.main(["lift", str(p), "--factor", "1.25"])
            self.assertEqual(np.asarray(Image.open(p.with_name("body_albedo.base.png")))[0, 0, 0], 100)
            self.assertEqual(np.asarray(Image.open(p))[0, 0, 0], 125)                # once, from the base
            Image.fromarray(np.full((4, 4, 3), 80, np.uint8)).save(p)               # a rebake replaces the albedo
            F.main(["lift", str(p), "--factor", "1.25"])
            self.assertEqual(np.asarray(Image.open(p.with_name("body_albedo.base.png")))[0, 0, 0], 80)   # the new base
            self.assertEqual(np.asarray(Image.open(p))[0, 0, 0], 100)


    def test_lift_to_concept_and_relift_after_tint(self):
        with tempfile.TemporaryDirectory() as d:
            p, c = Path(d) / "albedo.png", Path(d) / "front.png"
            Image.fromarray(np.full((4, 4, 3), 50, np.uint8)).save(p)
            sheet = np.full((8, 8, 3), 255, np.uint8); sheet[2:6, 2:6] = 100       # white sheet, figure L 100
            Image.fromarray(sheet).save(c)
            F.main(["lift", str(p), "--to-concept", str(c)])
            self.assertEqual(np.asarray(Image.open(p))[0, 0, 0], 100)
            shutil.copy2(p, p.with_name("albedo.tintbase.png"))
            Image.fromarray(np.full((4, 4, 3), 90, np.uint8)).save(p)               # as tint would write it ...
            (Path(d) / "albedo.tint.json").write_text(json.dumps({"out_sha256": F._sha(p)}))
            F.main(["lift", str(p), "--to-concept", str(c)])                         # ... the re-lift starts from the bake
            self.assertEqual(np.asarray(Image.open(p.with_name("albedo.base.png")))[0, 0, 0], 50)

    def test_relift_after_tint_uses_the_new_bake(self):
        with tempfile.TemporaryDirectory() as tmp:
            d = Path(tmp)
            p, lod, classification = d / "albedo.png", d / "lod.npz", d / "classification.json"
            np.savez(lod)
            classification.write_text('{"chains": []}', encoding="utf-8")
            lift = ["lift", str(p), "--factor", "1.25"]
            Image.new("RGB", (4, 4), (100, 100, 100)).save(p)
            F.main(lift)
            Image.new("RGB", (4, 4), (80, 80, 80)).save(p)  # rebake
            with mock.patch.object(F, "role_mask", return_value=np.ones((4, 4), dtype=bool)):
                F.main(["tint", str(p), "--lod", str(lod), "--classification", str(classification),
                        "--role", "wing=903020", "--mix", "1"])
            with Image.open(p) as tinted:
                self.assertNotEqual(tinted.getpixel((0, 0)), (80, 80, 80))

            F.main(lift)
            with Image.open(p.with_name("albedo.base.png")) as base, Image.open(p) as lifted:
                self.assertEqual(base.getpixel((0, 0)), (80, 80, 80))
                self.assertEqual(lifted.getpixel((0, 0)), (100, 100, 100))


class Tint(unittest.TestCase):
    def test_role_mask_and_tint_keep_shading(self):
        # #570: Lucion's wing membranes came out grey; the concept has them dark red
        lod = {"bones": np.array(["spine", "wing1"]), "bone_idx": np.array([[1, 0]] * 3 + [[0, 1]] * 3),
               "weights": np.array([[1.0, 0]] * 6), "tris": np.array([[0, 1, 2], [3, 4, 5]]), "mat": np.array([0, 0]),
               "materials": np.array(["body"]),
               "uv": np.array([[0, 0], [0.5, 0], [0, 0.5], [0.5, 0.5], [1, 0.5], [0.5, 1]], float)}
        chains = [{"role": "wing", "side": "L", "bones": ["wing1"]}]
        m = F.role_mask(lod, chains, "wing", (8, 8))
        self.assertTrue(m[1, 1] and not m[6, 6])                                     # row = v x height
        rgb = np.full((8, 8, 3), 0.5, np.float32); rgb[2, 1] = 0.25
        out = F.tint(rgb, m, (0.4, 0.1, 0.1), mix=1.0)
        np.testing.assert_allclose(out[1, 1], (0.4, 0.1, 0.1), atol=1e-6)
        np.testing.assert_allclose(out[2, 1], (0.2, 0.05, 0.05), atol=1e-6)        # darker texel stays darker
        np.testing.assert_allclose(out[6, 6], 0.5)

class MaterialDiagnostics(unittest.TestCase):
    def test_part_comparison_uses_uv_coverage_and_preserves_bake(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            enemy = root / "native" / "hd" / "character" / "enemy"
            enemy.mkdir(parents=True)
            (enemy / "native.json").write_text(json.dumps({"dependencies": {"textures": [
                {"path": "data/hd/character/enemy/skin_%s.png" % k} for k in ("alb", "orm")
            ]}}), encoding="utf-8")
            Image.new("RGB", (8, 8), (160, 160, 160)).save(enemy / "skin_alb.png")
            Image.new("RGB", (4, 4), (240, 200, 0)).save(enemy / "skin_orm.png")
            np.savez(root / "lod.npz", bones=["spine", "head"], bone_idx=[[1]] * 3 + [[0]] * 3 + [[1]] * 3,
                     weights=np.ones((9, 1)), tris=[[0, 1, 2], [3, 4, 5], [6, 7, 8]], mat=[0, 0, 1],
                     materials=["body", "helmet"],
                     uv=[[0, 0], [.25, 0], [0, .25]] + [[.5, .5], [1, .5], [.5, 1]] * 2)
            alb = np.full((8, 8, 3), 180, dtype=np.uint8)
            alb[:3, :3] = 0
            Image.fromarray(alb).save(root / "before.png")
            Image.new("RGB", (4, 4), (20, 5, 200)).save(root / "orm.png")
            Image.new("RGB", (8, 8), (150, 150, 150)).save(root / "after.png")
            Image.new("RGB", (4, 4), (240, 200, 0)).save(root / "after_orm.png")
            bake = root / "bake"
            bake.mkdir()
            rows, cols = np.indices((8, 8))
            Image.fromarray((((rows + cols) % 2) * 255).astype(np.uint8)).save(bake / "set1_albedo.png")
            Image.new("L", (8, 8), 180).save(bake / "set1_roughness.png")
            Image.new("L", (8, 8), 0).save(bake / "set1_metal.png")
            originals = {p: p.read_bytes() for p in root.rglob("*.png")}
            out = root / "out"
            args = ["material", "--ref", "native", "--ref-set", "skin", "--ref-root", str(root / "native"),
                    "--out", str(out), "--albedo", str(root / "before.png"), "--orm", str(root / "orm.png"),
                    "--lod", str(root / "lod.npz"), "--material", "body", "--bones", "head",
                    "--nonmetal", "--bake", str(bake),
                    "--bake-set", "1", "--after-albedo", str(root / "after.png"), "--after-orm", str(root / "after_orm.png"),
                    "--asset", "candidate.json", "--root", "before", "--after-root", "after",
                    "--dir64", "16", "--scale", "1.25", "--box", "0,0,4,4", "--ref-box", "2,2,6,6"]
            image = np.full((8, 8, 4), 128, dtype=np.uint8)
            image[0, 0, 3] = 0
            with (mock.patch("assetkit.view.scene.load_unit"),
                  mock.patch.object(F, "_material_binding", side_effect=[None, None, "missing NormalTexture"]),
                  mock.patch.object(F, "render", return_value={16: image}) as render):
                self.assertEqual(F.main(args), 0)
            self.assertEqual([call.args[2] for call in render.call_args_list], ["before", "after"])
            for call in render.call_args_list:
                self.assertEqual(call.args[4:6], ("16", 1.25))
                self.assertFalse(call.kwargs["casc_fallback"])
            self.assertEqual(render.call_args_list[1].args[3], ["after", str(root / "native")])
            report = json.loads((out / "material.json").read_text(encoding="utf-8"))
            maps = report["maps"]
            self.assertEqual(maps["before"]["texels"], 6)
            self.assertEqual(maps["before"]["black_texel_share"], 1.0)
            self.assertEqual(maps["before"]["roughness"]["p50"], 0.02)
            self.assertEqual(maps["before"]["occlusion"]["p50"], 0.078)
            self.assertEqual(maps["before"]["metal_share"], 1.0)
            self.assertEqual(len(maps["before"]["advice"]), 5)
            self.assertEqual(maps["after"]["black_texel_share"], 0)
            self.assertEqual(maps["bake"]["albedo_neighbor_L_delta_mean"], 1)
            self.assertEqual(report["views"]["before"]["16"]["figure_px"], 15)
            self.assertEqual(report["views"]["after"]["16"]["figure_px"], 15)
            self.assertNotIn("native", report["views"])
            self.assertIn("NormalTexture", report["incomplete_views"]["native"])
            self.assertTrue((out / "material_maps.png").exists())
            self.assertTrue((out / "material_views.png").exists())
            for p, contents in originals.items():
                self.assertEqual(p.read_bytes(), contents)

    def test_preview_checks_declared_maps_on_every_drawn_group(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            alb = root / "bound_alb.texture"
            orm = root / "bound_orm.texture"
            fs = SimpleNamespace(resolve=lambda logical: SimpleNamespace(path=root / logical))
            selected = {"AlbedoTexture": alb.name, "ORMTexture": orm.name, "NormalTexture": "bound_nrm.texture"}
            other = {"NormalTexture": "missing_nrm.texture"}
            loaded = {usage: SimpleNamespace(logical=path) for usage, path in selected.items()}
            mesh = SimpleNamespace(tris=[0, 1], groups=[(0, 1, selected, {}), (1, 1, other, {})])
            part = SimpleNamespace(track_only=False, meshes=[mesh], mesh_textures=[[loaded, {}]])
            unit = SimpleNamespace(parts=[part])
            self.assertIn("did not bind", F._material_binding(unit, fs, alb, root / "other_orm.texture"))
            self.assertIn("NormalTexture (missing_nrm.texture)", F._material_binding(unit, fs, alb, orm))
            mesh.groups[1] = (1, 0, other, {})
            self.assertIsNone(F._material_binding(unit, fs, alb, orm))
            mesh.groups[1] = (1, 1, {}, {})
            self.assertIsNone(F._material_binding(unit, fs, alb, orm))

    def test_single_channel_orm_is_rejected_before_decode_conversion(self):
        from assetkit.formats import d2r_texture

        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            png, bc4 = root / "single.png", root / "single.texture"
            Image.new("L", (4, 4), 170).save(png)
            d2r_texture.write_bc4(bc4, np.full((4, 4), 170, np.uint8))
            for path in (png, bc4):
                with self.subTest(path=path.name), self.assertRaisesRegex(SystemExit, "separate RGB channels"):
                    F._read_orm(path)

    def test_tiled_uvs_are_rejected_for_statistics(self):
        lod = {"tris": np.array([[0, 1, 2]]), "uv": np.array([[0, 0], [1.5, 0], [0, .5]])}
        with self.assertRaisesRegex(SystemExit, "Repack the selected charts"):
            F.role_mask(lod, [], None, (8, 8), reject_tiled=True)

    def test_profile_without_uv_coverage_does_not_count_padding_as_black(self):
        alb = np.zeros((4, 4, 3), np.float32)
        alb[1:3, 1:3] = .5
        profile = F.material_profile(alb, None)
        self.assertEqual(profile["texels"], 4)
        self.assertIsNone(profile["black_texel_share"])
        self.assertEqual(profile["albedo_neighbor_L_delta_mean"], 0)


class RenderMaths(unittest.TestCase):
    def test_figure_luma(self):
        rgb = np.zeros((4, 4, 3), np.uint8); rgb[:2] = 255
        alpha = np.zeros((4, 4), np.uint8); alpha[:2] = 255
        r = F.figure_luma(rgb, alpha)
        self.assertAlmostEqual(r["figure"], 1.0, 3)
        self.assertAlmostEqual(r["crop"], 0.5, 3)
        self.assertEqual(r["figure_px"], 8)

    def test_pale_or_skin(self):
        px = np.array([[[0.85, 0.83, 0.80], [0.85, 0.62, 0.48], [0.15, 0.12, 0.10], [0.6, 0.1, 0.1], [0.3, 0.4, 0.8]]], np.float32)
        self.assertEqual(F.pale_or_skin(px)[0].tolist(), [True, True, False, False, False])  # bone, skin | dark, red, blue

    def test_head_region_top_share(self):
        a = np.zeros((20, 10), np.uint8); a[5:15, 3:7] = 255
        m = F.head_region(a, top=0.2)
        self.assertEqual(np.nonzero(m.any(1))[0].tolist(), [5, 6])
        self.assertEqual(int(F.head_region(a, box=(0, 0, 10, 6)).sum()), 4)


class Hops(unittest.TestCase):
    P = {"root": None, "chest": "root", "neck": "chest", "head": "neck", "R_UpperArm": "chest", "R_ForeArm": "R_UpperArm",
         "R_Wrist": "R_ForeArm", "L_Thigh": "root"}

    def test_limbs_count_trunk_does_not(self):
        self.assertEqual(F.hops("R_Wrist", "L_Thigh", self.P), 5)
        self.assertEqual(F.hops("R_ForeArm", "R_Wrist", self.P), 1)
        self.assertEqual(F.hops("root", "head", self.P), 0)               # spine to head: never cut, never trimmed


class Place(unittest.TestCase):
    """#563: ICP seats a separately generated part on the body's region and reports the residual."""
    def scene(self):
        rng = np.random.default_rng(1)
        u = rng.normal(size=(6000, 3)); u /= np.linalg.norm(u, axis=1)[:, None]
        head = np.vstack([u * [0.3, 0.2, 0.35] + [0.1, 0.0, 7.0],              # an egg on top of a column,
                          u[:1500] * 0.08 + [0.38, -0.05, 7.1], u[:1500] * [0.05, 0.05, 0.15] + [0.1, 0.2, 7.3]])  # a nose, a horn
        trunk = np.c_[rng.uniform(-0.6, 0.6, 8000), rng.uniform(-0.3, 0.3, 8000), rng.uniform(0, 6.4, 8000)]
        a = np.radians(12); R = np.array([[np.cos(a), -np.sin(a), 0], [np.sin(a), np.cos(a), 0], [0, 0, 1]])
        s, t = 1.6, np.array([0.4, -0.2, 1.0])
        part = ((head - t) @ R) / s                                         # the part in its own frame: body = s R part + t
        return part, np.vstack([head, trunk]), (s, R, t)

    def test_icp_recovers_the_transform(self):
        from assetkit.monster3d import place
        part, body, (s0, R0, t0) = self.scene()
        region = body[body[:, 2] > 6.5]
        s, R, t, rep = place.icp(part, region)
        self.assertAlmostEqual(s, s0, delta=0.02)
        self.assertTrue(np.allclose(R, R0, atol=0.02), R)
        self.assertLess(rep["median"], 0.01)

    def test_cli_writes_the_transform_file(self):
        part, body, (s0, _, _) = self.scene()
        with tempfile.TemporaryDirectory() as t:
            t = Path(t); np.savez(t / "part.npz", v=part); np.savez(t / "body.npz", verts=body)
            F.main(["place", "--part", str(t / "part.npz"), "--body", str(t / "body.npz"), "--box=-1,-1,6.5,1,1,8",
                           "--out", str(t / "xf.npz"), "--json", str(t / "r.json")])
            with np.load(t / "xf.npz") as z:
                self.assertAlmostEqual(float(z["s"]), s0, delta=0.02)
            self.assertLess(json.loads((t / "r.json").read_text())["median"], 0.01)
            with self.assertRaises(SystemExit):
                F.main(["place", "--part", str(t / "part.npz"), "--body", str(t / "body.npz"), "--box=5,5,5,6,6,6",
                               "--out", str(t / "x2.npz")])


class ColourBakeGuard(unittest.TestCase):
    def test_no_diffuse_colour_bake(self):
        # Cycles' DIFFUSE colour pass is base colour x (1 - metallic): metal parts bake dark. Colour bakes go through EMIT.
        for p in BL.glob("*.py"):
            self.assertNotIn('type="DIFFUSE"', p.read_text(encoding="utf-8"), p.name)
            self.assertNotIn("type='DIFFUSE'", p.read_text(encoding="utf-8"), p.name)


def blender_exe():
    b = os.environ.get("ASSETKIT_M3D_BLENDER") or shutil.which("blender")
    return b if b and Path(b).is_file() else None


SETUP = r'''
import bpy, sys, math
from mathutils import Matrix
a = sys.argv[sys.argv.index("--") + 1:]; out, kind = a[0], a[1]
bpy.ops.wm.read_factory_settings(use_empty=True)
sc = bpy.context.scene
if kind == "colbake":
    def plane(name, z, base=None):
        bpy.ops.mesh.primitive_plane_add(size=1, location=(0, 0, z)); o = bpy.context.object; o.name = name
        m = bpy.data.materials.new(name); m.use_nodes = True; o.data.materials.append(m)
        if base:
            bs = m.node_tree.nodes["Principled BSDF"]; bs.inputs["Base Color"].default_value = base; bs.inputs["Metallic"].default_value = 1.0
            rgb = m.node_tree.nodes.new("ShaderNodeRGB"); rgb.outputs[0].default_value = (1, 0, 0, 1)
            m.node_tree.links.new(rgb.outputs[0], bs.inputs["Roughness"])     # a colour link into a scalar input
        return o
    lo = plane("lo", 0.0); hi = plane("hi", 0.01, (0.5, 0.5, 0.5, 1))
    lod = bpy.data.collections.new("LOD0"); sc.collection.children.link(lod); lod.objects.link(lo); sc.collection.objects.unlink(lo)
    bpy.ops.wm.save_as_mainfile(filepath=out); raise SystemExit(0)
arm = bpy.data.armatures.new("rig"); rig = bpy.data.objects.new("rig", arm); sc.collection.objects.link(rig)
bpy.context.view_layer.objects.active = rig; bpy.ops.object.mode_set(mode="EDIT")
if kind == "twohand":   # both arms, a sword rigid on R_Wrist along +y; the right arm swings, the left hand is free
    for n, h, t, p in (("root", (0, 0, 0), (0, 0, 1), None), ("chest", (0, 0, 1), (0, 0, 2), "root"),
                       ("R_UpperArm", (-0.3, 0, 1.8), (-0.8, 0, 1.8), "chest"), ("R_ForeArm", (-0.8, 0, 1.8), (-1.3, 0, 1.8), "R_UpperArm"),
                       ("R_Wrist", (-1.3, 0, 1.8), (-1.45, 0, 1.8), "R_ForeArm"),
                       ("L_UpperArm", (0.3, 0, 1.8), (0.3, -0.3, 0.95), "chest"), ("L_ForeArm", (0.3, -0.3, 0.95), (0.3, 0.0, 0.1), "L_UpperArm"),
                       ("L_Wrist", (0.3, 0.0, 0.1), (0.3, 0.0, 0.0), "L_ForeArm")):
        b = arm.edit_bones.new(n); b.head, b.tail = h, t
        if p: b.parent = arm.edit_bones[p]; b.use_connect = n != "R_UpperArm" and n != "L_UpperArm"
    bpy.ops.object.mode_set(mode="OBJECT")
    V, Fc = [], []
    for y in (-0.5, 0.5):
        for k in range(8):
            t = 2 * math.pi * k / 8; V.append((-1.5 + 0.03 * math.cos(t), y, 1.8 + 0.03 * math.sin(t)))
    Fc = [(k, (k + 1) % 8, 8 + (k + 1) % 8, 8 + k) for k in range(8)]
    me = bpy.data.meshes.new("body"); me.from_pydata(V, [], Fc); me.update(); me.materials.append(bpy.data.materials.new("sword_mat"))
    o = bpy.data.objects.new("body", me); sc.collection.objects.link(o)
    o.vertex_groups.new(name="R_Wrist").add(list(range(len(V))), 1.0, "REPLACE")
    o.parent = rig; o.modifiers.new("Armature", "ARMATURE").object = rig
    pb = rig.pose.bones["R_UpperArm"]; pb.rotation_mode = "XYZ"
    act = bpy.data.actions.new("swing"); act.use_fake_user = True; rig.animation_data_create(); rig.animation_data.action = act
    for f, a in ((0, 0.0), (10, 0.4)):
        pb.rotation_euler = (0, 0, a); pb.keyframe_insert("rotation_euler", frame=f)
    idle = bpy.data.actions.new("idle"); rig.animation_data.action = idle    # active, no fake user: only this user keeps it
    if getattr(idle, "slots", None) is not None and not idle.slots:
        pb.keyframe_insert("rotation_euler", frame=0)
    rig.animation_data.use_nla = True
    if getattr(rig.animation_data, "action_slot", None) is not None:
        rig.animation_data.action_slot = None                              # an active clip with no slot
    sc.frame_set(7, subframe=0.25)
    bpy.ops.wm.save_as_mainfile(filepath=out); raise SystemExit(0)
for n, h, t, p in (("root", (0, 0, 0), (0, 0, 1), None), ("chest", (0, 0, 1), (0, 0, 2), "root"),
                   ("R_UpperArm", (-0.3, 0, 1.8), (-0.8, 0, 1.8), "chest"), ("R_ForeArm", (-0.8, 0, 1.8), (-1.3, 0, 1.8), "R_UpperArm"),
                   ("R_Wrist", (-1.3, 0, 1.8), (-1.45, 0, 1.8), "R_ForeArm"), ("L_Thigh", (0.2, 0, 1), (0.2, 0, 0.5), "root")):
    b = arm.edit_bones.new(n); b.head, b.tail = h, t
    if p: b.parent = arm.edit_bones[p]
bpy.ops.object.mode_set(mode="OBJECT")
V, Fc, G, M = [], [], [], []
def quad(ps, gs):
    i = len(V); V.extend(ps); G.extend(gs); Fc.append((i, i + 1, i + 2, i + 3)); M.append(0)
def tube(cx, cz, y0, y1, r, n, g, m):
    i0 = len(V)
    for y in (y0, y1):
        for k in range(n):
            t = 2 * math.pi * k / n; V.append((cx + r * math.cos(t), y, cz + r * math.sin(t))); G.append(g)
    for k in range(n):
        Fc.append((i0 + k, i0 + (k + 1) % n, i0 + n + (k + 1) % n, i0 + n + k)); M.append(m)
sx = -1.38 if kind == "beside" else -1.5                                                  # "beside": grip next to the fist
tube(sx, 1.8, -0.5, 0.5, 0.03, 12, {"R_Wrist": 1}, 1)                                     # the sword, rigid on the wrist
tube(-1.5, 1.8, -0.06, 0.06, 0.04, 16, {"R_Wrist": 1} if kind == "beside" else {"R_ForeArm": 0.6, "R_Wrist": 0.4}, 0)  # fist
quad([(-0.2, 0.3, 1.5), (0.2, 0.3, 1.5), (0.2, 0.3, 0.5), (-0.2, 0.3, 0.5)], [{"chest": 1}] * 2 + [{"root": 1}] * 2)   # trunk
quad([(-1.3, 0.3, 1.8), (-1.2, 0.3, 1.8), (0.25, 0.3, 0.6), (0.15, 0.3, 0.6)], [{"R_ForeArm": 1}] * 2 + [{"L_Thigh": 1}] * 2)  # bridge
quad([(-0.6, 0.9, 1.0), (-0.5, 0.9, 1.0), (-0.5, 0.9, 0.9), (-0.6, 0.9, 0.9)], [{"R_UpperArm": 1}] * 4)   # cloth far from the arm
quad([(-1.0, 0.05, 1.8), (-0.9, 0.05, 1.8), (-0.9, 0.05, 1.7), (-1.0, 0.05, 1.7)], [{"R_ForeArm": 0.7, "L_Thigh": 0.3}] * 4)  # sliver
quad([(-0.1, 0.4, 1.3), (0.1, 0.4, 1.3), (0.1, 0.4, 1.1), (-0.1, 0.4, 1.1)],
     [{"chest": 0.3, "root": 0.25, "R_UpperArm": 0.2, "R_ForeArm": 0.15, "L_Thigh": 0.1}] * 4)   # five influences
dz = 1.0 if kind == "posed" else 0.0
me = bpy.data.meshes.new("body"); me.from_pydata([(x, y, z + dz) for x, y, z in V], [], Fc); me.update()
o = bpy.data.objects.new("body", me)
lod = bpy.data.collections.new("LOD0"); sc.collection.children.link(lod); lod.objects.link(o)
for n in ("body_mat", "sword_mat"):
    me.materials.append(bpy.data.materials.new(n))
for p, m in zip(me.polygons, M):
    p.material_index = m
for i, g in enumerate(G):
    for n, w in g.items():
        (o.vertex_groups.get(n) or o.vertex_groups.new(name=n)).add([i], w, "REPLACE")
o.parent = rig; o.modifiers.new("Armature", "ARMATURE").object = rig
if kind == "posed":   # the mesh authored in a pose: the whole rig lifted by 1
    rig.pose.bones["root"].matrix = Matrix.Translation((0, 0, 1)) @ arm.bones["root"].matrix_local
if kind == "rest":    # one action: the arm swings the sword 40 degrees about the shoulder; the thigh stays
    pb = rig.pose.bones["R_UpperArm"]; pb.rotation_mode = "XYZ"
    act = bpy.data.actions.new("swing"); act.use_fake_user = True; rig.animation_data_create(); rig.animation_data.action = act
    for f, a in ((0, 0.0), (10, 0.7)):
        pb.rotation_euler = (0, 0, a); pb.keyframe_insert("rotation_euler", frame=f)
    rig.animation_data.action = None
bpy.ops.wm.save_as_mainfile(filepath=out)
'''

DUMP = r'''
import bpy, sys, json
o = bpy.data.objects["body"]; gn = {g.index: g.name for g in o.vertex_groups}
json.dump({"verts": [list(v.co) for v in o.data.vertices], "faces": len(o.data.polygons),
           "groups": [{gn[g.group]: g.weight for g in v.groups} for v in o.data.vertices]}, open(sys.argv[-1], "w"))
'''


PROBE2H = r'''
import bpy
r = bpy.data.objects["rig"]; a = bpy.data.actions["swing"]; ad = r.animation_data; sc = bpy.context.scene
print("SAVED", ad.action.name, getattr(ad, "action_slot", None) is None, sc.frame_current, round(sc.frame_subframe, 3),
      r.data.pose_position, ad.use_nla)
r.animation_data.action = a
if getattr(a, "slots", None):
    r.animation_data.action_slot = a.slots[0]
bpy.context.scene.frame_set(10); p = r.pose.bones
d = (r.matrix_world @ p["L_Wrist"].head) - (r.matrix_world @ p["R_Wrist"].head)
print("D2H %.4f" % d.length)
import numpy as np
o = bpy.data.objects["body"]; ev = o.evaluated_get(bpy.context.evaluated_depsgraph_get()); me = ev.to_mesh()
V = np.array([(o.matrix_world @ v.co)[:] for v in me.vertices]); c = V.mean(0); ax = np.linalg.svd(V - c)[2][0]
w = np.array((r.matrix_world @ p["L_Wrist"].head)[:]) - c
print("AXIS %.4f" % np.linalg.norm(w - ax * (w @ ax)))
print("STATE", "idle" in bpy.data.actions, r.animation_data.use_nla)
'''


@unittest.skipUnless(blender_exe(), "no Blender (set ASSETKIT_M3D_BLENDER or put blender on PATH)")
class BlenderTools(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory(); cls.d = Path(cls.tmp.name)
        (cls.d / "setup.py").write_text(SETUP); (cls.d / "dump.py").write_text(DUMP)
        for k in ("rest", "posed", "colbake", "beside", "twohand"):
            cls.bl(None, cls.d / "setup.py", str(cls.d / (k + ".blend")), k)

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    @staticmethod
    def bl(blend, script, *args):
        head = [blender_exe(), "-b"] + ([str(blend)] if blend else ["--factory-startup"])
        return subprocess.run(head + ["-noaudio", "--python-exit-code", "1", "--python", str(script), "--", *map(str, args)],
                              capture_output=True, text=True, timeout=600)

    def fid(self, blend, *args):
        r = self.bl(blend, BL / "fidelity_bl.py", *args)
        line = next((l for l in r.stdout.splitlines() if l.startswith("FID")), None)
        self.assertIsNotNone(line, r.stdout[-2000:] + r.stderr[-2000:])
        return r.returncode, json.loads(line.split(" ", 2)[2])

    def dump(self, blend):
        out = self.d / (Path(blend).stem + ".json")
        self.bl(blend, self.d / "dump.py", out)
        return json.loads(out.read_text())

    def test_islands(self):
        rc, rep = self.fid(self.d / "rest.blend", "islands", "--min-faces", "5", "--keep", "2", "--save", self.d / "isl.blend")
        self.assertEqual((rc, rep["islands"], len(rep["removed"]), rep["left_islands"]), (0, 7, 5, 2))
        self.assertEqual(self.dump(self.d / "isl.blend")["faces"], 28)              # sword 12 + fist 16

    def test_weights_and_grip(self):
        rc, rep = self.fid(self.d / "rest.blend", "grip", "--hand", "R_Wrist", "--weapon-material", "sword")
        self.assertEqual((rc, rep["pass"]), (1, False))                              # the fist follows the forearm: no hand
        args = ["--wrist", "R_Wrist", "--wrist-radius", "0.12", "--wrist-extend", "0.1", "--arm-reach", "0.5",
                "--cloth-bone", "chest", "--max-hops", "2", "--cut-bridges"]
        rc, wrep = self.fid(self.d / "rest.blend", "weights", *args, "--save", self.d / "w.blend")
        self.assertEqual(wrep["wrist_R_Wrist"], 32)                                  # the fist ring (the sword's ends are far)
        self.assertEqual(wrep["arm_cloth_to_chest"], 4)
        self.assertEqual(wrep["trimmed_vertices"], 4)
        self.assertEqual(wrep["bridges_cut"], 1)
        w = self.dump(self.d / "w.blend")
        self.assertEqual(w["faces"], 12 + 16 + 5 - 1)
        self.assertEqual(wrep["limited_to_4"], 4)
        self.assertTrue(all(len(g) <= 4 and abs(sum(g.values()) - 1) < 1e-4 for g in w["groups"] if g))
        five = [g for g in w["groups"] if "root" in g and "chest" in g]
        self.assertTrue(five and all("L_Thigh" not in g for g in five))            # the weakest influence went
        self.assertTrue(all("L_Thigh" not in g for g in w["groups"] if "R_ForeArm" in g))
        rc, rep = self.fid(self.d / "w.blend", "grip", "--hand", "R_Wrist", "--weapon-material", "sword")
        self.assertEqual((rc, rep["pass"], rep["sectors_45deg"]), (0, True, 8))
        # the same mesh authored in a pose: the guards measure in that pose, then the mesh goes back to rest
        rc, rep2 = self.fid(self.d / "posed.blend", "weights", *args, "--to-rest", "--save", self.d / "wp.blend")
        self.assertEqual({k: rep2[k] for k in wrep if k != "saved"}, {k: wrep[k] for k in wrep if k != "saved"})
        self.assertTrue(np.allclose(self.dump(self.d / "wp.blend")["verts"], w["verts"], atol=1e-4))

    def test_weights_envelope_and_smooth(self):
        # envelope: the sliver's two top corners lie on the forearm (0.05 off it) and move rigidly with it alone
        rc, rep = self.fid(self.d / "rest.blend", "weights", "--envelope", "R_UpperArm,R_ForeArm", "--envelope-radius", "0.08",
                           "--save", self.d / "env.blend")
        self.assertEqual((rc, rep["envelope"]), (0, 2))
        g = self.dump(self.d / "env.blend")["groups"]
        self.assertEqual(g[68:70], [{"R_ForeArm": 1.0}] * 2)
        self.assertTrue(all("L_Thigh" in x for x in g[70:72]))                     # the sliver's lower corners are off it
        # the blend toward the parent over the first half of the forearm: t 0.4 and 0.2 along it
        rc, rep = self.fid(self.d / "rest.blend", "weights", "--envelope", "R_ForeArm", "--envelope-radius", "0.08",
                           "--envelope-blend", "0.5", "--save", self.d / "envb.blend")
        g = self.dump(self.d / "envb.blend")["groups"]
        for x, ua in zip(g[68:70], (0.1, 0.3)):
            self.assertAlmostEqual(x["R_UpperArm"], ua, places=4); self.assertAlmostEqual(x["R_ForeArm"], 1 - ua, places=4)
        # with the wrist guard and a bridge cut first, the closed fist keeps its wrist through the envelope and smoothing
        rc, rep = self.fid(self.d / "rest.blend", "weights", "--wrist", "R_Wrist", "--wrist-radius", "0.12", "--wrist-extend",
                           "0.1", "--cut-bridges", "--envelope", "R_ForeArm,R_Wrist", "--envelope-radius", "0.3",
                           "--smooth", "3", "--save", self.d / "envw.blend")
        self.assertEqual((rc, rep["wrist_R_Wrist"], rep["bridges_cut"]), (0, 32, 1))
        g = self.dump(self.d / "envw.blend")["groups"]
        self.assertTrue(all(x == {"R_Wrist": 1.0} for x in g[24:56]), g[24:56])
        # a wrist set after the bridge (the sliver's top corners, 68-69): the cut drops the bridge's 4 vertices before them
        rc, rep = self.fid(self.d / "rest.blend", "weights", "--wrist", "R_ForeArm", "--wrist-radius", "0.08", "--cut-bridges",
                           "--smooth", "3", "--save", self.d / "envr.blend")
        self.assertEqual((rep["wrist_R_ForeArm"], rep["bridges_cut"]), (2, 1))
        self.assertEqual(self.dump(self.d / "envr.blend")["groups"][64:66], [{"R_ForeArm": 1.0}] * 2)
        r = self.bl(self.d / "rest.blend", BL / "fidelity_bl.py", "weights", "--envelope", "nope", "--envelope-radius", "0.1",
                    "--save", self.d / "x.blend")
        self.assertIn("no bone nope", r.stdout + r.stderr)
        # smoothing: the trunk's chest and root corners share weights; the sword (mainly on the --rigid wrist) keeps its own
        rc, rep = self.fid(self.d / "rest.blend", "weights", "--smooth", "5", "--rigid", "R_Wrist", "--save", self.d / "sm.blend")
        self.assertEqual((rc, rep["smoothed"]), (0, 76 - 24))
        g = self.dump(self.d / "sm.blend")["groups"]
        self.assertTrue(all(x == {"R_Wrist": 1.0} for x in g[:24]))
        trunk = g[24 + 32: 24 + 32 + 4]
        self.assertTrue(all("chest" in x and "root" in x and 0.2 < x["chest"] < 0.8 for x in trunk), trunk)

    def test_grip_seat(self):
        # the grip beside the fist fails, and --seat moves it into the fist
        rc, rep = self.fid(self.d / "beside.blend", "grip", "--hand", "R_Wrist", "--weapon-material", "sword")
        self.assertEqual((rc, rep["pass"]), (1, False))
        self.assertLess(rep["sectors_45deg"], 7)
        rc, rep = self.fid(self.d / "beside.blend", "grip", "--hand", "R_Wrist", "--weapon-material", "sword",
                           "--seat", "--save", self.d / "seated.blend")
        self.assertEqual((rc, rep["pass"], rep["sectors_45deg"]), (0, True, 8))
        self.assertTrue(np.allclose(rep["seat_offset"], [-0.12, 0, 0], atol=0.01), rep["seat_offset"])
        rc, rep = self.fid(self.d / "seated.blend", "grip", "--hand", "R_Wrist", "--weapon-material", "sword")
        self.assertEqual((rc, rep["pass"]), (0, True))
        (self.d / "pp.py").write_text("import bpy; print('PP', bpy.data.objects['rig'].data.pose_position)")
        self.assertIn("PP POSE", self.bl(self.d / "seated.blend", self.d / "pp.py").stdout)   # the rig still plays its clips

    def test_gripframes(self):
        base = ["gripframes", "--hand", "R_Wrist", "--weapon-material", "sword", "--tip", "-1.5,0.5,1.8"]
        rc, rep = self.fid(self.d / "rest.blend", *base, "--thumb", "0,1,0")            # thumb along the blade
        self.assertEqual((rc, rep["pass"]), (0, True))
        self.assertLess(rep["thumb_worst_deg"], 1.0)
        rc, rep = self.fid(self.d / "rest.blend", *base, "--thumb", "0,0,1")            # thumb across it
        self.assertEqual((rc, rep["pass"]), (1, False))
        self.assertAlmostEqual(rep["thumb_worst_deg"], 90, delta=1)
        # an off hand that stays put while the sword swings leaves the grip
        rc, rep = self.fid(self.d / "rest.blend", *base, "--thumb", "0,1,0", "--off-hand", "L_Thigh",
                           "--off-centre", "-1.5,0,1.8", "--off-tol", "0.05")
        self.assertEqual((rc, rep["pass"]), (1, False))
        self.assertLess(rep["actions"]["swing"]["off_hand_max"] - rep["off_worst"], 1e-6)
        self.assertGreater(rep["off_worst"], 0.2)
        rc, rep = self.fid(self.d / "rest.blend", *base, "--thumb", "0,1,0", "--actions", "nope")
        self.assertEqual((rc, rep["pass"], rep["why"]), (1, False, "no action nope"))

    def test_colbake_keeps_metal_colour(self):
        rc, rep = self.fid(self.d / "colbake.blend", "colbake", "--high", "hi", "--out", self.d / "cb", "--size", "64")
        px = np.asarray(Image.open(self.d / "cb" / "albedo.png").convert("RGB"))[16:48, 16:48]
        self.assertAlmostEqual(float(np.median(px)), 188, delta=6)                  # base 0.5 linear = sRGB 188, metal 1.0


    def test_pbrbake_writes_the_texture_phase_inputs(self):
        rc, rep = self.fid(self.d / "colbake.blend", "pbrbake", "--high", "hi", "--out", self.d / "pb", "--size", "64")
        self.assertEqual((rc, rep["kinds"]), (0, ["albedo", "roughness", "metal"]))
        med = lambda n: float(np.median(np.asarray(Image.open(self.d / "pb" / n).convert("L"))[16:48, 16:48]))
        self.assertAlmostEqual(med("albedo.png"), 188, delta=6)                    # base colour kept on a metal part
        # pure red linked into Roughness reads as Blender's colour-to-float (luminance 0.2126), stored linear
        self.assertAlmostEqual(med("roughness.png"), 54, delta=6)
        self.assertAlmostEqual(med("metal.png"), 255, delta=3)

    def test_two_hand_grip_follows_the_swing(self):
        base = ["grip", "--two-hand", "--hand", "R_Wrist", "--off-hand", "L_Wrist", "--weapon-material", "sword",
                "--spacing", "0.15", "--toward", "-1.5,0.5,1.8", "--pole", "0,-1,0"]
        rc, rep = self.fid(self.d / "twohand.blend", *base, "--actions", "swing", "--save", self.d / "2h.blend")
        self.assertEqual((rc, rep["pass"], rep["chain"]), (0, True, ["L_UpperArm", "L_ForeArm"]), rep)
        self.assertEqual(rep["actions"]["swing"]["frames"], 11)
        self.assertLess(rep["worst"], 0.02)
        # the keys are in the saved file: at the last frame the off wrist sits 0.15 along the swung blade from the main wrist
        (self.d / "probe2h.py").write_text(PROBE2H)
        out = self.bl(self.d / "2h.blend", self.d / "probe2h.py").stdout
        # the off wrist is on the blade itself, not on a line beside it
        self.assertLess(float(out.split("AXIS ")[1].split()[0]), 0.02, out)
        self.assertLess(rep["actions"]["swing"]["off_axis_max"], 0.02)
        self.assertIn("STATE True True", out)                             # the file's other clip and NLA setting kept
        self.assertIn("SAVED idle True 7 0.25 POSE True", out)           # its clip, unset slot, frame and pose, as before
        rc, rep = self.fid(self.d / "twohand.blend", *base, "--actions", "nope")
        self.assertEqual((rc, rep["pass"]), (1, False))                  # a usage error: nothing solved
        far = [x if x != "0.15" else "9" for x in base]                  # out of reach: reported, not a failed call
        rc, rep = self.fid(self.d / "twohand.blend", *far, "--actions", "swing")
        self.assertEqual((rc, rep["pass"]), (0, False))
        self.assertIn("advice", rep)


if __name__ == "__main__":
    unittest.main()


class BlenderPaths(unittest.TestCase):
    def test_path_options_made_absolute(self):
        got = F.abs_paths(["--high", "hi", "--out", "pbr/", "--save=o.blend", "--size", "2048"])
        self.assertEqual(got[:2], ["--high", "hi"])
        self.assertEqual(got[3], str(Path("pbr/").resolve()))
        self.assertEqual(got[4:6], ["--save", str(Path("o.blend").resolve())])
        self.assertEqual(got[6:], ["--size", "2048"])

