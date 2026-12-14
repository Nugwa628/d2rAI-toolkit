"""assetkit.formats.d2r_hair (StandardHair: the lighting table and ps_hair_p) and view/shaders.wgsl fs_hair."""
import importlib.util
import unittest
from types import SimpleNamespace

import numpy as np

from assetkit.formats import d2r_hair as h


def brute_mip(base, src, keep):
    """cs_generate_hair_mips_c written out texel by texel (WhiteoutFlakes' BuildMip without its precomputed sides)."""
    ns = src.shape[0]
    no = ns // 2
    out = np.zeros((no, no, no, 4))
    c = lambda i: (i + 0.5) / no   # noqa: E731
    for oz in range(no):
        for oy in range(no):
            for ox in range(no):
                acc = np.zeros(4)
                for cc in range(ns):
                    for a in range(ns):
                        s = h.sample(src, a / ns, c(oy), cc / ns)
                        b = h.sample(base, c(ox) - a / ns + 1.0, 1.0 - cc / ns, c(oz))
                        acc[:3] += (s[:3] + s[3]) * b[:3]
                        acc[3] += s[3] * b[3]
                avg = acc / ns / ns
                out[oz, oy, ox] = avg + keep * (h.sample(base, c(ox), c(oy), c(oz)) - avg)
    return out


def smooth_table(seed=1):
    """Six mips of a low-frequency table (bilinear filtering on the GPU and the CPU then agree closely)."""
    rng = np.random.default_rng(seed)
    mips = []
    for m in range(h.MIPS):
        n = h.mip_size(m)
        g = (np.arange(n) + 0.5) / n
        Z, Y, X = np.meshgrid(g, g, g, indexing="ij")
        ph = rng.random(4) * 6.28
        vol = np.stack([0.5 + 0.4 * np.sin(2 * np.pi * X + ph[k]) * np.cos(2 * np.pi * Y + 0.5 * k) *
                        np.cos(np.pi * Z + ph[(k + 1) % 4]) for k in range(4)], -1)
        mips.append(vol.astype(np.float16).astype(np.float32))
    return mips


class TableTests(unittest.TestCase):
    def test_dds_round_trip_and_refusals(self):
        vol = np.random.default_rng(0).random((64, 64, 64, 4)).astype(np.float32)
        back = h.read_volume(h.write_volume(vol))
        np.testing.assert_allclose(back, vol.astype(np.float16), rtol=0, atol=0)
        with self.assertRaises(ValueError):
            h.read_volume(b"DDS " + bytes(200))
        bad = bytearray(h.write_volume(vol))
        bad[84] = 0
        with self.assertRaises(ValueError):
            h.read_volume(bytes(bad))

    def test_sample_wraps_every_axis(self):
        vol = np.random.default_rng(2).random((4, 4, 4, 4))
        np.testing.assert_allclose(h.sample(vol, 0.125, 0.375, 0.625), vol[2, 1, 0])       # a texel centre
        np.testing.assert_allclose(h.sample(vol, 1.125, -0.625, 0.625), vol[2, 1, 0])      # wrapped
        np.testing.assert_allclose(h.sample(vol, 0.0, 0.125, 0.125), (vol[0, 0, 0] + vol[0, 0, 3]) / 2)

    def test_build_mip_matches_the_written_out_rule(self):
        rng = np.random.default_rng(4)
        base = rng.random((4, 4, 4, 4))
        keep = float(np.exp(-0.5 * 1.7))
        np.testing.assert_allclose(h.build_mip(base, base, keep), brute_mip(base, base, keep), rtol=1e-6, atol=1e-7)
        m1 = h.build_mip(base, base, keep)
        np.testing.assert_allclose(h.build_mip(base, m1, keep), brute_mip(base, m1, keep), rtol=1e-6, atol=1e-7)

    def test_keep_one_is_mip_zero_resampled(self):
        base = np.random.default_rng(5).random((8, 8, 8, 4))
        m1 = h.build_mip(base, base, 1.0)
        c = (np.arange(4) + 0.5) / 4
        Z, Y, X = np.meshgrid(c, c, c, indexing="ij")
        np.testing.assert_allclose(m1, h.sample(base, X, Y, Z), rtol=1e-6)

    def test_build_table_sizes_and_layers(self):
        vol = np.full((64, 64, 64, 4), 0.25, np.float32)
        mips = h.build_table(h.write_volume(vol), 1.0)
        self.assertEqual([m.shape[0] for m in mips], [64, 32, 16, 8, 4, 2])
        # a constant table: the average is (0.25 + 0.25) x 0.25 for rgb and 0.25 x 0.25 for alpha, eased back to 0.25
        keep = np.exp(-0.5)
        np.testing.assert_allclose(mips[1][0, 0, 0], [0.125 + keep * 0.125] * 3 + [0.0625 + keep * 0.1875], rtol=1e-6)
        lay = h.layers(mips)
        self.assertEqual([x.shape for x in lay][:2], [(64, 64, 64, 4), (64, 32, 32, 4)])
        self.assertTrue(np.all(lay[1][32:] == 0))


class ShadeTests(unittest.TestCase):
    def test_game_acos(self):
        x = np.linspace(-1, 1, 101)
        np.testing.assert_allclose(h.game_acos(x), np.arccos(x), atol=1e-4)

    def test_material_params(self):
        ed = {"RootInfluence": 0.3, "Thickness": 4.0, "ReflectanceTexture": "hd/global/textures/hair/a.dds"}
        p = h.params_from(ed.get, set(ed))
        self.assertEqual((p.root_influence, p.height_influence, p.thickness, p.reflectance),
                         (0.3, 0.125, 4.0, "hd/global/textures/hair/a.dds"))
        hash(p)     # gpu._material_draws compares material params as a set

    def test_constant_table_shading(self):
        mips = [np.full((h.mip_size(m),) * 3 + (4,), [0.2, 0.3, 0.4, 0.5]) for m in range(h.MIPS)]
        p = h.HairParams(diffuse=2.0, specular=0.5)
        fr = h.frame([[0, 0, 1.0]], [[1.0, 0, 0]], [1.0], [[0, 1.0, 0]], [[1, 0, 0, 1]], [[0, 0, 1.0]], p)
        out = h.shade(mips, fr, [[1.0, 1.0, 1.0]], [1.0], p, directional=[((0, 0, 1.0), (1.0, 1.0, 1.0))])
        # colour lobes x Diffuse on the albedo, the white lobe x Specular facing the eye (light at the eye: 1)
        np.testing.assert_allclose(out[0], [0.4 + 0.25, 0.6 + 0.25, 0.8 + 0.25])
        out = h.shade(mips, fr, [[1.0, 1.0, 1.0]], [0.5], p)
        np.testing.assert_allclose(out[0], [0.5, 0.5, 0.5])     # HRT alpha short of 1 adds the albedo unlit

    def test_lod_from_hrt(self):
        p = h.HairParams(root_influence=0.5, height_influence=0.25, thickness=2.0)
        fr = h.frame([[0, 0, 1.0]], [[1.0, 0, 0]], [1.0], [[0, 1.0, 0]], [[0.0, 1.0, 0, 1]], [[0, 0, 1.0]], p)
        self.assertAlmostEqual(float(fr.lod[0]), (1 - 0.5) * (1 + 0.25 * -1) * 2.0)


@unittest.skipUnless(importlib.util.find_spec("wgpu"), "needs wgpu")
class GpuTests(unittest.TestCase):
    def test_fs_hair_matches_the_cpu_reference(self):
        from assetkit.view import camera, gpu, scene
        try:
            g = gpu.Renderer(msaa=1)
        except Exception as exc:      # no adapter
            self.skipTest(f"no GPU: {exc}")
        mips = smooth_table()
        table = scene.Texture("hair.dds", -1, h.layers(mips))
        p = h.HairParams(root_influence=0.2, height_influence=0.1, thickness=1.7, diffuse=1.3, specular=0.8)
        cam = camera.OrthoCamera(k=10.0)
        r, up, w = cam.basis()
        P = np.array([-r - up, r - up, r + up, -r + up]) * 2.0 + np.array([0.0, 3.0, 0.0])
        N = np.tile(w, (4, 1))
        tan = np.hstack([np.tile(r, (4, 1)), np.ones((4, 1))])
        uv = np.array([[0, 1], [1, 1], [1, 0], [0, 0]], float)
        tris = np.array([[0, 1, 2], [0, 2, 3]])
        part = SimpleNamespace(layers=[], name="hair")
        mesh = SimpleNamespace(uv=uv, name="hair")
        prep = gpu.Prepared([])
        g._prepare_draw(prep, part, mesh, tris, {scene.HAIR_TABLE: table}, {"hair": p, "alpha_cut": 0.5},
                        P, N, tan, 1.0, "unit")
        self.assertEqual([d.blend for d in prep.draws], [0.0, 1.0])          # the cut and its blended fringe
        light = gpu.Light(ambient=(0.2, 0.25, 0.3), key_dir=tuple(w + 0.6 * r + 0.3 * up), key_col=(1.0, 0.9, 0.8))
        img = g.render_rect(prep, cam, (32, 32), (0, 0, 64, 64), "lit", light, glow=False)
        o = cam.to_pixels(np.array([[0.0, 3.0, 0.0]]), (32, 32))[0]
        px = img[int(o[1]), int(o[0]), :3]
        fr = h.frame(N[:1], tan[:1, :3], tan[:1, 3], [[0, 1.0, 0]], [[1, 0, 0, 1]], [w], p)
        kd = np.asarray(light.key_dir) / np.linalg.norm(light.key_dir)
        ref = h.shade(mips, fr, [[1.0, 1.0, 1.0]], [1.0], p, directional=[(kd, light.key_col)], sky=light.ambient)[0]
        np.testing.assert_allclose(px, ref, rtol=0.03, atol=0.01)


if __name__ == "__main__":
    unittest.main()
