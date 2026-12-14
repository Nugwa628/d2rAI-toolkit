"""Multi-set monsters (texture sets sharing one UV square): per-set texel rasters (texproj.texel_raster), per-set glow
models (s5_glow.set_groups) and the viewer's per-material glow layers (scene.subset_host, Layer.applies). Synthetic data."""
import unittest

try:
    import numpy as np
except ImportError as _e:
    raise unittest.SkipTest("assetkit needs numpy (assetkit/requirements.txt): %s" % _e)

from assetkit.monster3d import texproj
from assetkit.view import scene

# two unit squares (two triangles each) far apart in space, both on the full UV square: two texture sets
V = np.array([[0, 0, 0], [1, 0, 0], [1, 0, 1], [0, 0, 1], [5, 0, 0], [6, 0, 0], [6, 0, 1], [5, 0, 1]], float)
F = np.array([[0, 1, 2], [0, 2, 3], [4, 5, 6], [4, 6, 7]])
UV = np.array([[[0, 0], [1, 0], [1, 1]], [[0, 0], [1, 1], [0, 1]]] * 2, float)


class TexelRaster(unittest.TestCase):
    def test_sets_stay_apart(self):
        for sel, x0 in (([0, 1], 0.0), ([2, 3], 5.0)):
            pos, nrm, cov = texproj.texel_raster(V, F, UV, 32, sel)
            self.assertGreater(cov.mean(), 0.95)
            got = pos[cov]
            self.assertTrue(((got[:, 0] >= x0 - 1e-6) & (got[:, 0] <= x0 + 1 + 1e-6)).all())   # only this set's faces
            # row 0 is v = 0 (bottom-up, as texture_bl prep): texel (row 3, col 20) sits at u = 20.5/32, v = 3.5/32
            np.testing.assert_allclose(pos[3, 20], [x0 + 20.5 / 32, 0, 3.5 / 32], atol=1e-6)
            np.testing.assert_allclose(np.abs(nrm[cov][:, 1]), 1, atol=1e-6)

    def test_prep_per_set(self):
        import tempfile
        from pathlib import Path
        with tempfile.TemporaryDirectory() as tmp:
            np.savez(Path(tmp) / "m.npz", verts=V, faces=F, uv=UV, mat=np.array([0, 0, 1, 1]))
            self.assertEqual(texproj.cmd_prep(Path(tmp) / "m.npz", tmp, 16), ["0", "1"])
            with np.load(Path(tmp) / "prep_1.npz") as p:
                self.assertGreater(p["pos"][p["cov"]][:, 0].min(), 4.9)
                self.assertEqual(len(p["tris"]), 4)                        # every face occludes


class GlowSets(unittest.TestCase):
    def test_set_groups(self):
        from assetkit.monster3d import s5_glow
        tree = {"Meshes": [{"PrimaryTopology": {"Groups": [{"MaterialIndex": 0, "TriCount": 10},
                                                           {"MaterialIndex": 1, "TriCount": 4}]}}]}
        self.assertEqual(s5_glow.set_groups(tree, 1), 4)
        self.assertEqual(tree["Meshes"][0]["PrimaryTopology"]["Groups"], [{"MaterialIndex": 1, "TriCount": 4}])


def _part(name, nverts, albedos):
    tex = lambda a: {"AlbedoTexture": scene.Texture(a, 0, [])}  # noqa: E731
    m = type("M", (), {"pos": np.zeros((nverts, 3)), "tris": np.zeros((2 * len(albedos), 3), int), "maps": {},
                       "groups": [(2 * i, 2, {}, {}) for i in range(len(albedos))]})()
    return scene.Part(name, name, [m], None, tex(albedos[0]), mesh_textures=[[tex(a) for a in albedos]])


class GlowLayers(unittest.TestCase):
    def test_subset_host(self):
        body = _part("torso", 8, ["body_alb", "head_alb", "staff_alb"])
        host, mats = scene.subset_host([body], _part("glow", 8, ["head_alb"]))
        self.assertIs(host, body)
        self.assertEqual(mats, frozenset({"head_alb"}))
        self.assertIsNone(scene.subset_host([body], _part("shell", 9, ["head_alb"])))   # another mesh: not a subset
        self.assertIsNone(scene.subset_host([body], _part("glow", 8, ["other_alb"])))

    def test_layer_applies(self):
        L = scene.Layer("vfx_glow_s1", "fx", None, None, materials=frozenset({"head_alb"}))
        self.assertTrue(L.applies({"AlbedoTexture": scene.Texture("head_alb", 0, [])}))
        self.assertFalse(L.applies({"AlbedoTexture": scene.Texture("body_alb", 0, [])}))
        self.assertTrue(scene.Layer("all", "fx", None, None).applies({}))


if __name__ == "__main__":
    unittest.main()
