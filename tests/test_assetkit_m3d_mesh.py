"""assetkit.monster3d.meshmath (the numpy half of the mesh refine step) on synthetic meshes: the gate numbers, islands, the
polar ratio grid and morph, the neck landmark, normalise. No game files; the graft's bake source runs mesh_bl.py in Blender
when one is found (ASSETKIT_M3D_BLENDER or `blender` on PATH)."""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

try:
    import numpy as np
except ImportError as _e:
    raise unittest.SkipTest("meshmath needs numpy: %s" % _e)

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from assetkit.monster3d import meshmath as mm  # noqa: E402


def cube(c=(0, 0, 0), s=1.0):
    v = np.array([[x, y, z] for x in (0, 1) for y in (0, 1) for z in (0, 1)], float) * s + np.asarray(c, float)
    q = [(0, 1, 3, 2), (4, 6, 7, 5), (0, 4, 5, 1), (2, 3, 7, 6), (0, 2, 6, 4), (1, 5, 7, 3)]
    f = np.array([t for a, b, c_, d in q for t in ((a, b, c_), (a, c_, d))], np.int32)
    return v, f


def column(r_of_z, zs, n=48):
    """closed lathe (a bottle) with radius r_of_z(z) at each height, capped at both ends"""
    th = np.linspace(0, 2 * np.pi, n, endpoint=False)
    v = np.concatenate([np.stack([r_of_z(z) * np.cos(th), r_of_z(z) * np.sin(th), np.full(n, z)], 1) for z in zs])
    f = []
    for i in range(len(zs) - 1):
        for k in range(n):
            a, b, c, d = i * n + k, i * n + (k + 1) % n, (i + 1) * n + k, (i + 1) * n + (k + 1) % n
            f += [(a, b, d), (a, d, c)]
    lo, hi = len(v), len(v) + 1
    v = np.concatenate([v, [[0, 0, zs[0]], [0, 0, zs[-1]]]])
    for k in range(n):
        f += [(lo, (k + 1) % n, k), (hi, (len(zs) - 1) * n + k, (len(zs) - 1) * n + (k + 1) % n)]
    return v, np.array(f, np.int32)


class Gate(unittest.TestCase):
    def test_closed_cube(self):
        v, f = cube()
        g = mm.gate(v, f, 12)
        self.assertEqual((g["open_edges"], g["islands"], g["triangles"], g["min_z"]), (0, 1, 12, 0.0))
        self.assertTrue(g["closed"] and g["ok"])

    def test_open_island_budget_floor(self):
        v, f = cube()
        self.assertFalse(mm.gate(v, f[:-1], 12)["ok"])                    # one triangle missing: open
        self.assertEqual(mm.gate(v, f[:-1], 12)["open_edges"], 3)
        self.assertFalse(mm.gate(v, f, 11)["ok"])                         # over budget
        self.assertFalse(mm.gate(v - [0, 0, 0.5], f, 12)["ok"])           # under the floor
        v2, f2 = mm.join((v, f), cube((5, 0, 0)))
        g = mm.gate(v2, f2, 24)
        self.assertEqual(g["islands"], 2); self.assertFalse(g["ok"])

    def test_drop_islands(self):
        v, f = mm.join(column(lambda z: 1.0, [0, 1, 2, 3]), cube((9, 9, 9), 0.1))
        v2, f2 = mm.drop_islands(v, f)
        self.assertEqual(mm.gate(v2, f2, len(f2))["islands"], 1)
        self.assertEqual(len(f2), len(f) - 12)
        self.assertEqual(len(mm.drop_islands(v, f, 1)[1]), len(f))        # min_tris keeps the small one too


class Ratio(unittest.TestCase):
    def test_gauss_matches_scipy(self):
        try:
            from scipy import ndimage
        except ImportError:
            self.skipTest("no scipy")
        a = np.random.RandomState(0).rand(20, 24)
        ref = ndimage.gaussian_filter(a, (1.0, 1.5), mode=("nearest", "wrap"))
        self.assertLess(np.abs(mm.gauss(a, (1.0, 1.5)) - ref).max(), 1e-6)

    def test_morph_takes_part_to_body_outline(self):
        # body neck radius 1 (and 1.0 above the cut), part radius 2 up to its crown: morphed below h_full it must read 1 * inset
        zs = np.arange(-1, 1.0001, 0.05)
        body = column(lambda z: 1.0, zs); part = column(lambda z: 2.0, zs)
        h0, dz, na, nz = -0.6, 0.05, 36, 25
        Rb = mm.outline(body[0], h0, dz, nz, na, 1.5); Rp = mm.outline(part[0], h0, dz, nz, na, 3.0)
        self.assertAlmostEqual(Rb[5].min(), 1.0, 2); self.assertAlmostEqual(Rp[5].max(), 2.0, 2)
        ratio = mm.ratio_grid(Rb, Rp, 10, 0.97, (1.0, 1.5))
        self.assertAlmostEqual(ratio[5].mean(), 0.97 * 0.5, 2)
        out = mm.morph_part(part[0], ratio, h0, dz, 0.0, 0.3)
        r = np.hypot(out[:, 0], out[:, 1])
        low = (part[0][:, 2] < 0) & (part[0][:, 2] > -0.5)
        self.assertLess(abs(r[low].mean() - 0.97), 0.03)                  # at the body's radius, 3% inside
        up = part[0][:, 2] > 0.3
        self.assertTrue(np.allclose(out[up], part[0][up]))                # untouched above h_end

    def test_asymmetric_part_keeps_asymmetry(self):
        zs = np.arange(-1, 1.0001, 0.05)
        v, f = column(lambda z: 1.0, zs)
        v = v.copy(); v[v[:, 0] > 0.5, 0] *= 1.6                          # one lopsided side
        Rb = mm.outline(column(lambda z: 1.0, zs)[0], -0.6, 0.05, 25, 36, 2.5)
        Rp = mm.outline(v, -0.6, 0.05, 25, 36, 2.5)
        out = mm.morph_part(v, mm.ratio_grid(Rb, Rp, 10), -0.6, 0.05, 0.0, 0.3)
        self.assertGreater(out[:, 0].max() + out[:, 0].min(), 0.0 - 1e-9)  # still not mirrored: no symmetry forced
        self.assertAlmostEqual(np.hypot(out[:, 0], out[:, 1])[(v[:, 2] < -0.1) & (v[:, 2] > -0.5)].max(), 0.97, 1)

    def test_frame(self):
        R = mm.frame([0, 0, 0], [1, 0, 0])
        self.assertTrue(np.allclose(R @ [1, 0, 0], [0, 0, 1])); self.assertTrue(np.allclose(R @ R.T, np.eye(3)))


class Landmarks(unittest.TestCase):
    def body(self):
        # trunk radius 3 to z 6, neck radius 1 at z 8, head radius 2 at z 9, crown at 10
        prof = [(0, 2.0), (6, 3.0), (7, 2.0), (8, 1.0), (9, 2.0), (10, 0.5)]
        zs = np.linspace(0, 10, 200)
        return column(lambda z: np.interp(z, *zip(*prof)), zs, 60)

    def test_find_neck(self):
        z, r, xy = mm.find_neck(self.body()[0])
        self.assertAlmostEqual(z, 8.0, delta=0.15); self.assertAlmostEqual(r, 1.0, delta=0.15)
        reg = mm.default_region(self.body()[0], {"h_end": 0.5})
        self.assertEqual(reg["h_end"], 0.5); self.assertAlmostEqual(reg["origin"][2], z)

    def test_normalise(self):
        v, f = self.body()
        g = np.stack([v[:, 0] + 5, v[:, 2] + 3, -v[:, 1]], 1)             # glTF: y up, offset, facing +z
        n = mm.normalise(g, 5.0)
        self.assertAlmostEqual(n[:, 2].min(), 0.0); self.assertAlmostEqual(n[:, 2].max(), 5.0)
        self.assertLess(abs(np.median(n[np.abs(n[:, 2] - 3.1) < 0.03][:, 0])), 0.05)   # trunk centred, not the bbox
        n2 = mm.normalise(np.stack([g[:, 2], g[:, 1], -g[:, 0]], 1), 5.0, "+x")   # the same body facing glTF +x
        self.assertLess(np.abs(n2 - n).max(), 1e-6)


def blender_exe():
    b = os.environ.get("ASSETKIT_M3D_BLENDER") or shutil.which("blender")
    return b if b and Path(b).is_file() else None


@unittest.skipUnless(blender_exe(), "no Blender (set ASSETKIT_M3D_BLENDER or put blender on PATH)")
class GraftHigh(unittest.TestCase):
    def test_high_poly_is_cut_like_the_game_mesh(self):
        # a column (radius 0.25, top at 2) with a small head (radius 0.15, z 1.6..1.9) grafted at z 1.6: the body above
        # the cut (z 1.59) must be gone from the bake source too, or the old body overlaps the new head
        body = column(lambda z: 0.25, np.linspace(0, 2, 201))
        head = column(lambda z: max(0.02, 0.15 * np.sqrt(max(0.0, 1 - ((z - 1.75) / 0.15) ** 2))), np.linspace(1.6, 1.9, 31))
        with tempfile.TemporaryDirectory() as d:
            d = Path(d)
            np.savez(d / "body.npz", verts=body[0], faces=body[1]); np.savez(d / "head.npz", verts=head[0], faces=head[1])
            spec = {"height": 2.0, "body": str(d / "body.npz"), "tris": 4000, "voxel": 0.01,
                    "parts": [{"file": str(d / "head.npz"), "region": {"origin": [0, 0, 1.6]}}]}
            (d / "spec.json").write_text(json.dumps(spec))
            script = ROOT / "assetkit" / "monster3d" / "blender" / "mesh_bl.py"
            r = subprocess.run([blender_exe(), "-b", "--factory-startup", "-noaudio", "--python", str(script), "--", "refine",
                                str(d / "spec.json"), str(d / "out.npz")], capture_output=True, text=True, timeout=300)
            self.assertTrue((d / "out_high.npz").is_file(), r.stdout[-2000:] + r.stderr[-2000:])
            hv, gv = np.load(d / "out_high.npz")["verts"], np.load(d / "out.npz")["verts"]
        self.assertGreater(len(hv), len(gv))                                   # same shape, only denser
        rad = np.hypot(hv[:, 0], hv[:, 1])
        self.assertFalse(((hv[:, 2] > 1.70) & (rad > 0.2)).any())             # no old body beside the new head
        self.assertLess(hv[:, 2].max(), 1.91)                                  # the body's top cap is cut away
        self.assertGreater(hv[:, 2].max(), 1.85)                               # the head is there


if __name__ == "__main__":
    unittest.main()
