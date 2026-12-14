"""glb node transforms and part placement (assetkit.monster3d.meshmath.read_glb / neck_region / default_region, place.py) on
synthetic data. No game files, no Blender, no images."""
import json
import struct
import sys
import tempfile
import unittest
from pathlib import Path

try:
    import numpy as np
except ImportError as _e:
    raise unittest.SkipTest("part placement needs numpy: %s" % _e)

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from assetkit.monster3d import meshmath as mm, place  # noqa: E402


def glb(js, blob, path):
    j = json.dumps(js).encode()
    j += b" " * (-len(j) % 4)
    blob += b"\0" * (-len(blob) % 4)
    body = struct.pack("<II", len(j), 0x4E4F534A) + j + struct.pack("<II", len(blob), 0x004E4942) + blob
    Path(path).write_bytes(b"glTF" + struct.pack("<II", 2, 12 + len(body)) + body)
    return path


TRI = np.array([[0, 0, 0], [1, 0, 0], [0, 1, 0]], np.float32)


def one_mesh(nodes, scene_nodes=(0,), pad=0, indices=None, extra=None):
    """A glb with one triangle mesh (mesh 0) and the given nodes; POSITION rows are 12 + pad bytes apart."""
    rows = np.zeros((3, 3 + pad // 4), np.float32)
    rows[:, :3] = TRI
    blob = rows.tobytes()
    js = {"asset": {"version": "2.0"}, "buffers": [{"byteLength": len(blob)}], "nodes": nodes,
          "scenes": [{"nodes": list(scene_nodes)}], "scene": 0,
          "bufferViews": [{"buffer": 0, "byteLength": len(blob), **({"byteStride": 12 + pad} if pad else {})}],
          "accessors": [{"bufferView": 0, "componentType": 5126, "count": 3, "type": "VEC3"}],
          "meshes": [{"primitives": [{"attributes": {"POSITION": 0}, **({"mode": extra} if extra else {})}]}]}
    if indices is not None:
        ib = np.array(indices, np.uint16).tobytes()
        js["bufferViews"].append({"buffer": 0, "byteOffset": len(blob), "byteLength": len(ib)})
        js["accessors"].append({"bufferView": 1, "componentType": 5123, "count": len(indices), "type": "SCALAR"})
        js["meshes"][0]["primitives"][0]["indices"] = 1
        blob += ib
        js["buffers"][0]["byteLength"] = len(blob)
    return js, blob


class ReadGlb(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.p = Path(self.tmp.name) / "m.glb"

    def test_trs_hierarchy(self):
        s = np.sqrt(0.5)
        js, blob = one_mesh([{"translation": [10, 0, 0], "rotation": [0, 0, s, s], "scale": [2, 3, 4], "children": [1]},
                             {"translation": [0, 0, 5], "mesh": 0}])
        v, f = mm.read_glb(glb(js, blob, self.p))
        self.assertEqual(f.tolist(), [[0, 1, 2]])
        # p0 = (0,0,0) -> (0,0,5) -> S (0,0,20) -> R about z (0,0,20) -> T (10,0,20); p1 = (1,0,0) -> (10,2,20); p2 = (0,1,0) -> (7,0,20)
        np.testing.assert_allclose(v, [[10, 0, 20], [10, 2, 20], [7, 0, 20]], atol=1e-5)

    def test_matrix_node(self):
        js, blob = one_mesh([{"mesh": 0, "matrix": [1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, 1, 2, 3, 1]}])
        v, _ = mm.read_glb(glb(js, blob, self.p))
        np.testing.assert_allclose(v[0], [1, 2, 3])

    def test_byte_stride_and_unindexed(self):
        js, blob = one_mesh([{"mesh": 0}], pad=4)
        v, f = mm.read_glb(glb(js, blob, self.p))
        np.testing.assert_allclose(v, TRI)
        self.assertEqual(f.tolist(), [[0, 1, 2]])

    def test_indexed(self):
        js, blob = one_mesh([{"mesh": 0}], indices=[2, 1, 0])
        self.assertEqual(mm.read_glb(glb(js, blob, self.p))[1].tolist(), [[2, 1, 0]])

    def test_place_reads_a_plain_glb_without_trimesh(self):
        from unittest import mock
        js, blob = one_mesh([{"mesh": 0, "translation": [1, 0, 0]}])
        with mock.patch.dict(sys.modules, {"trimesh": None}):           # import trimesh would fail
            v = place.load_vertices(glb(js, blob, self.p))
        np.testing.assert_allclose(v, np.asarray(TRI) + [1, 0, 0])

    def test_raises_on_what_it_cannot_read(self):
        js, blob = one_mesh([{"mesh": 0}])
        js["extensionsRequired"] = ["KHR_draco_mesh_compression"]
        with self.assertRaisesRegex(ValueError, "extensions"):
            mm.read_glb(glb(js, blob, self.p))
        js, blob = one_mesh([{"mesh": 0}], extra=1)
        with self.assertRaisesRegex(ValueError, "not triangles"):
            mm.read_glb(glb(js, blob, self.p))
        js, blob = one_mesh([{"mesh": 0}])
        js["accessors"][0]["normalized"] = True
        with self.assertRaisesRegex(ValueError, "accessor"):
            mm.read_glb(glb(js, blob, self.p))


def column(r, h, n=60000, seed=1):
    """points on the wall of a column of radius r and height h, feet at 0"""
    g = np.random.default_rng(seed)
    a, z = g.uniform(0, 2 * np.pi, n), g.uniform(0, h, n)
    return np.stack([r * np.cos(a), r * np.sin(a), z], 1)


class Region(unittest.TestCase):
    def test_given_origin_sizes_reach_from_the_body_there_and_skips_find_neck(self):
        body = column(0.3, 3.0)
        legs = body[body[:, 2] < 1.5]                    # nothing between 70 and 85 % of its own height but the top slab
        legs[:, 2] *= 0.1                                # a flat pancake: find_neck's window holds too few points
        with self.assertRaises(ValueError):
            mm.default_region(legs)
        reg = mm.default_region(body, {"origin": [0, 0, 1.0]})
        self.assertAlmostEqual(reg["reach_body"], 1.7 * 0.3, delta=0.1)
        self.assertEqual(reg["origin"], [0, 0, 1.0])

    def test_tilted_axis_radius(self):
        body = column(0.3, 3.0)
        self.assertAlmostEqual(mm.radius_at(body, np.array([0, 0, 1.5]), [0, 0, 1]), 0.3, delta=0.04)

    def test_no_body_at_origin(self):
        with self.assertRaises(ValueError):
            mm.radius_at(column(0.3, 3.0), np.array([5, 5, 1.5]), [0, 0, 1])

    def test_neck_region_from_landmarks(self):
        body = column(0.4, 4.0)
        lm = {"height": 4.0, "chains": {"axial_C": {"present": True, "root": [0, 0, 1.0], "tip": [0, 0, 4.0],
                                                   "length": 3.0, "neck": [0.5, 0.6]},
                                        "arm_L": {"present": True, "root": [1, 0, 2], "tip": [2, 0, 2], "length": 1}}}
        r = mm.neck_region(lm, body)
        self.assertAlmostEqual(r["origin"][2], 1.0 + 0.6 * 3.0, delta=0.1)     # 0.6 of the way up the chain
        self.assertLess(abs(r["axis"][2] - 1), 0.01)
        lm["chains"]["axial_C"].update(tip=[0, 3.0, 3.0], length=float(np.hypot(3, 2)))   # leaning toward +y (a quadruped)
        a = np.array(mm.neck_region(lm, body)["axis"])
        self.assertAlmostEqual(float(np.linalg.norm(a)), 1.0, places=6)
        self.assertGreater(a[1], 0.5)
        lm["chains"]["axial_C"].pop("neck")
        self.assertIsNone(mm.neck_region(lm, body))


def tube(cx, z0, z1, r=0.3, n=12, m=20):
    """an open tube mesh (verts, faces) around the vertical line x = cx from z0 to z1"""
    a = np.linspace(0, 2 * np.pi, n, endpoint=False)
    v = np.array([[cx + r * np.cos(t), r * np.sin(t), z] for z in np.linspace(z0, z1, m) for t in a])
    f = [[i * n + j, i * n + (j + 1) % n, (i + 1) * n + j] for i in range(m - 1) for j in range(n)]
    f += [[i * n + (j + 1) % n, (i + 1) * n + (j + 1) % n, (i + 1) * n + j] for i in range(m - 1) for j in range(n)]
    return v, np.array(f)


class LimbCut(unittest.TestCase):
    def test_open_edges_ignore_seam_splits(self):
        v = np.array([[0, 0, 0], [1, 0, 0], [0, 1, 0], [0, 0, 1]], float)
        f = np.array([[0, 2, 1], [0, 1, 3], [0, 3, 2], [1, 2, 3]])
        self.assertEqual(mm.open_edges(v, f), 0)
        vs = np.concatenate([v, v[[1]]])                                  # vertex 1 split at a seam: still closed
        self.assertEqual(mm.open_edges(vs, np.array([[0, 2, 1], [0, 4, 3], [0, 3, 2], [4, 2, 3]])), 0)
        self.assertEqual(mm.open_edges(v, f[:3]), 3)

    def test_nearest_chain(self):
        lm = {"chains": {"arm_R": {"present": True, "root": [-1, 0, 3], "tip": [-1.5, 0, 1.6]},
                         "leg_R": {"present": True, "root": [-0.5, 0, 1.5], "tip": [-0.5, 0, 0]},
                         "wing_R": {"present": False, "root": [-1.4, 0, 1.4], "tip": [-1.4, 0, 1.4]}}}
        p = np.array([[-1.6, 1.5], [-0.6, 1.2]])                          # (x, z): the hand, the thigh it touches
        self.assertEqual(mm.nearest_chain(p, lm, (0, 2)).tolist(), ["arm_R", "leg_R"])

    def test_cut_takes_only_the_piece_at_the_ring(self):
        arm, leg = tube(2.0, 2.0, 5.0), tube(0.0, 0.0, 3.0)
        v, f = mm.join(arm, leg)
        m = mm.cut_faces(v, f, np.array([2.0, 0, 3.5]), [0, 0, -1], 0.0, 0.5)   # a hanging hand cut at its wrist
        c = v[f].mean(1)
        self.assertTrue(m[(c[:, 0] > 1) & (c[:, 2] < 3.4)].all())               # the hand goes
        self.assertFalse(m[c[:, 0] < 1].any())                                  # the leg below the wrist stays
        self.assertFalse(m[c[:, 2] > 3.7].any())                                # and so does the forearm

    def test_limb_region_at_the_end_joint(self):
        body = np.concatenate([column(0.4, 4.0), tube(0.7, 1.0, 3.0, 0.15, 24, 60)[0]])
        lm = {"height": 4.0, "chains": {"arm_R": {"present": True, "root": [0.7, 0, 3.0], "tip": [0.7, 0, 1.0], "length": 2.0},
                                        "leg_L": {"present": False, "reason": "no mesh part found for it"}}}
        r = mm.limb_region(lm, body, "arm_R", 0.75)
        self.assertLess(np.abs(np.array(r["origin"]) - [0.7, 0, 1.5]).max(), 0.05)
        self.assertLess(abs(r["axis"][2] + 1), 0.01)                            # toward the hand
        self.assertAlmostEqual(mm.default_region(body, r)["reach_body"], 1.7 * 0.15, delta=0.05)   # the arm, not the trunk
        with self.assertRaisesRegex(ValueError, "no mesh part"):
            mm.limb_region(lm, body, "leg_L", 0.8)


def l_part(n=30000, seed=2):
    """an L-shaped solid in world axes (y, z): a base 2 wide and 1 high, and a block on its -y end up to z = 2; 1 thick in x"""
    g = np.random.default_rng(seed)
    p = g.uniform([-0.5, -1, 0], [0.5, 1, 1], (n, 3))
    q = g.uniform([-0.5, -1, 1], [0.5, 0, 2], (n // 2, 3))
    return np.concatenate([p, q])


class Place(unittest.TestCase):
    side = place.View(ppu=10.0, feet=100.0, cx=50.0, centre=0.0, sign=1)

    def crop_of(self, world, view, pad=3):
        """(mask, (x0, y0)) the silhouette of world points (y, z) in `view`, as a crop of the reference image"""
        col, row = view.pixel(world[:, 1], world[:, 2])
        c0, c1, r0, r1 = int(col.min()) - pad, int(col.max()) + pad + 1, int(row.min()) - pad, int(row.max()) + pad + 1
        m = np.zeros((r1 - r0, c1 - c0), bool)
        m[(row - r0).astype(int), (col - c0).astype(int)] = True
        from itertools import product
        for dy, dx in product((-1, 0, 1), repeat=2):                          # close the gaps between sample points
            m[np.clip((row - r0).astype(int) + dy, 0, m.shape[0] - 1), np.clip((col - c0).astype(int) + dx, 0, m.shape[1] - 1)] = True
        return m, (c0, r0)

    def test_view_from_mask(self):
        m = np.zeros((120, 80), bool)
        m[10:100, 30:50] = True                                               # 90 rows tall, feet at row 100
        v = place.View.from_mask(m, 9.0, centre=0.5)
        self.assertAlmostEqual(v.ppu, 10.0)
        self.assertAlmostEqual(v.feet, 100.0)
        self.assertAlmostEqual(v.cx, 39.5, delta=0.6)
        h, z = v.world(v.cx, 100)
        self.assertAlmostEqual(float(h), 0.5, delta=0.1)
        self.assertAlmostEqual(float(z), 0.0)

    def test_recovers_any_quarter_turn_scale_and_offset(self):
        world = l_part()
        crop, org = self.crop_of(world, self.side)
        for k in range(4):
            c, s = [(1, 0), (0, 1), (-1, 0), (0, -1)][k]
            turned = world @ np.array([[c, s, 0], [-s, c, 0], [0, 0, 1]], float).T * 3.7 + [5, -2, 40]
            out, rep = place.place_part(turned, crop, org, self.side)
            self.assertTrue(rep["ok"], rep)
            self.assertAlmostEqual(rep["iou"], 1.0, delta=0.15)
            err = np.abs(out[:, 1:].mean(0) - world[:, 1:].mean(0))
            self.assertLess(err.max(), 0.15, (k, err))                        # the L is back where it was in y and z
            self.assertAlmostEqual(out[:, 0].mean(), 0.0, delta=0.1)          # centred on the trunk column

    def test_mirrored_side_view(self):
        view = place.View(10.0, 100.0, 50.0, 0.0, sign=-1)
        world = l_part()
        crop, org = self.crop_of(world, view)
        out, rep = place.place_part(world * 2.0, crop, org, view)
        self.assertLess(np.abs(out[:, 1:].mean(0) - world[:, 1:].mean(0)).max(), 0.15)

    def test_width_from_the_front_view(self):
        world = l_part()
        crop, org = self.crop_of(world, self.side)
        front = place.View(10.0, 100.0, 50.0, centre=0.0)
        fm = np.zeros((120, 100), bool)
        fm[:, 40:60] = True                                                   # 20 px = 2.0 units wide at every height
        out, rep = place.place_part(world, crop, org, self.side, front, fm)
        self.assertAlmostEqual(float(np.ptp(out[:, 0])), 2.0, delta=0.15)
        plain, _ = place.place_part(world, crop, org, self.side)
        self.assertAlmostEqual(float(np.ptp(plain[:, 0])), 1.0, delta=0.15)   # without a front view: the y/z scale

    def test_stretch_is_reported(self):
        world = l_part()
        crop, org = self.crop_of(world, self.side)
        front = place.View(10.0, 100.0, 50.0, centre=0.0)
        fm = np.zeros((120, 100), bool)
        fm[:, 45:55] = True                                                   # as wide as the L: no stretch
        _, rep = place.place_part(world * 3.0, crop, org, self.side, front, fm)
        self.assertAlmostEqual(rep["stretch"], 1.0, delta=0.1)
        _, rep = place.place_part(world * [6.0, 3.0, 3.0], crop, org, self.side, front, fm)   # generated twice too wide
        self.assertAlmostEqual(rep["stretch"], 2.0, delta=0.2)

    def test_off_centre_part_from_its_own_silhouette(self):
        try:
            import scipy  # noqa: F401
        except ImportError:
            self.skipTest("needs scipy")
        world = l_part()
        crop, org = self.crop_of(world, self.side)
        front = place.View(10.0, 100.0, 50.0, centre=0.0)
        fm = np.zeros((120, 160), bool)
        fm[:, 45:55] = True                                                   # the trunk
        fm[78:100, 100:130:4] = fm[78:100, 101:130:4] = True                  # a claw at x 5..8: three-pixel gaps between fingers
        fm[80:84, 100:130] = True                                             # its palm, joining the fingers
        out, rep = place.place_part(world, crop, org, self.side, front, fm, at_x=6.0)
        self.assertAlmostEqual(float(out[:, 0].mean()), 6.5, delta=0.3)       # on the claw, not the trunk or the hint
        self.assertAlmostEqual(float(np.ptp(out[:, 0])), 3.0, delta=0.3)      # the whole claw, not one finger

    def test_a_crop_that_does_not_match_is_reported(self):
        world = l_part()
        org = (0, 0)
        _, rep = place.place_part(world, np.eye(20, dtype=bool), org, self.side)   # a diagonal line is not an L
        self.assertFalse(rep["ok"])

    def test_side_sign_picks_the_way_the_monster_faces(self):
        body = column(0.3, 3.0, 8000)
        body = np.concatenate([body, body[:2000] * [1, 1, 0.3] + [0, -1.2, 0.6]])        # a snout toward -y
        for s in (1, -1):
            truth = place.View(10.0, 100.0, 50.0, 0.0, s)
            col, row = truth.pixel(body[:, 1], body[:, 2])
            m = np.zeros((110, 100), bool)
            for dy in (-1, 0, 1):
                for dx in (-1, 0, 1):
                    m[(row + dy).astype(int), (col + dx).astype(int)] = True
            self.assertEqual(place.side_sign(m, 3.0, body).sign, s)


class RefMask(unittest.TestCase):
    def test_opaque_sheet_with_half_opaque_rows_uses_the_colour(self):
        from PIL import Image
        a = np.full((40, 40, 4), 200, np.uint8)
        a[..., 3] = 255
        a[-2:, :, 3] = 193                    # a generator's half-opaque bottom rows: not a silhouette
        a[10:30, 15:25, :3] = 40              # the figure
        with tempfile.TemporaryDirectory() as d:
            f = Path(d) / "v.png"
            Image.fromarray(a).save(f)
            m = place.ref_mask(f)
        self.assertEqual(int(m.sum()), 200)


if __name__ == "__main__":
    unittest.main()
