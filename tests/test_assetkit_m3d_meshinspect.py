"""Focused pre-rig probes on synthetic surfaces and unlit crops."""
import unittest

try:
    import numpy as np
    from scipy.spatial import cKDTree  # noqa: F401
except ImportError as error:
    raise unittest.SkipTest(f"mesh inspection needs NumPy and SciPy: {error}")

from assetkit.monster3d import meshinspect


class Geometry(unittest.TestCase):
    def test_bridge_with_duplicate_seam_vertices(self):
        verts = np.array([[0, 0, 0], [1, 0, 0], [0, 1, 0], [1, 0, 0], [0, 1, 0], [2, 1, 0]])
        faces = np.array([[0, 1, 2], [3, 4, 5]])
        report = meshinspect.geometry(verts, faces, [-1, -1, -1, 3, 2, 1], verts[0], verts[5])
        self.assertTrue(report["shared_surface"])
        self.assertIsNone(report["crossing"])
        self.assertIn("fused/shared", report["flags"][0])

    def test_attachment_outside_region_does_not_join_the_patches(self):
        verts = np.array([[0, 0, 0], [1, 0, 0], [0, 1, 0], [2, 0, 0], [3, 0, 0], [3, 1, 0], [1, 3, 0]])
        faces = np.array([[0, 1, 2], [3, 4, 5], [1, 2, 6], [2, 6, 3], [6, 3, 5]])
        report = meshinspect.geometry(verts, faces, [-1, -1, -1, 4, 2, 1], verts[0], verts[4])
        self.assertFalse(report["shared_surface"])
        self.assertIsNone(report["crossing"])
        self.assertEqual(report["flags"], [])
        whole = meshinspect.geometry(verts, faces, [-1, -1, -1, 4, 4, 1], verts[0], verts[4])
        self.assertTrue(whole["shared_surface"])

    def test_separate_patches_can_intersect(self):
        verts = np.array([[0, 0, 0], [3, 0, 0], [0, 3, 0], [1, 1, -1], [1, 1, 1], [1, 2, 1]])
        faces = np.array([[0, 1, 2], [3, 4, 5]])
        report = meshinspect.geometry(verts, faces, [-1, -1, -2, 4, 4, 2], verts[0], verts[3])
        self.assertFalse(report["shared_surface"])
        np.testing.assert_allclose(report["crossing"], [1, 1, 0])
        self.assertIn("intersection", report["flags"][0])

    def test_shared_corner_does_not_hide_crossing(self):
        verts = np.array([[0, 0, 0], [3, 0, 0], [0, 3, 0], [0, 0, 0], [1, 1, -1], [1, 1.5, 1]])
        faces = np.array([[0, 1, 2], [3, 4, 5]])
        bounds = [-1, -1, -2, 4, 4, 2]
        report = meshinspect.geometry(verts, faces, bounds, verts[1], verts[4])
        self.assertFalse(report["shared_surface"])
        np.testing.assert_allclose(report["crossing"], [1, 1.25, 0])
        with self.assertRaisesRegex(ValueError, "corner shared by separate surfaces"):
            meshinspect.geometry(verts, faces, bounds, verts[0], verts[4])
        verts[5, 2] = -1
        report = meshinspect.geometry(verts, faces, bounds, verts[1], verts[4])
        self.assertEqual(report["flags"], [])

    def test_bad_region_and_ambiguous_anchor(self):
        verts = np.array([[0, 0, 0], [1, 0, 0], [0, 1, 0]])
        faces = np.array([[0, 1, 2]])
        with self.assertRaisesRegex(ValueError, "same local vertex"):
            meshinspect.geometry(verts, faces, [-1, -1, -1, 2, 2, 1], verts[0], [0, 0.1, 0])
        with self.assertRaisesRegex(ValueError, "no complete triangles"):
            meshinspect.geometry(verts, faces, [-1, -1, -1, 0.5, 0.5, 1], verts[0], verts[0])


class Texture(unittest.TestCase):
    def setUp(self):
        self.clean = np.full((12, 12, 4), 255, dtype=np.uint8)
        self.clean[:, :, :3] = np.where(np.indices((12, 12)).sum(axis=0) % 2, 160, 80)[..., None]

    def test_directional_detail_loss_against_source(self):
        smear = self.clean.copy()
        smear[..., :3] = self.clean[:, :1, :3]
        report = meshinspect.texture(smear, self.clean)
        self.assertEqual(report["flags"], ["Possible projection smear: much less horizontal detail than the reference"])
        self.assertEqual(meshinspect.texture(self.clean, self.clean)["flags"], [])

    def test_opaque_black_counts_and_transparent_padding_does_not(self):
        dark = self.clean.copy()
        dark[..., :3] = 0
        dark[0, :, 3] = 0
        report = meshinspect.texture(dark)
        self.assertEqual(report["texels"], 132)
        self.assertEqual(report["luminance"]["p90"], 0)
        self.assertIn("Very dark", report["flags"][0])
        clean_padded = dark.copy()
        clean_padded[1:, :, :3] = self.clean[1:, :, :3]
        self.assertEqual(meshinspect.texture(clean_padded, self.clean)["flags"], [])

    def test_bright_source_cues_bake_darkening(self):
        source = np.full((12, 12, 4), 255, dtype=np.uint8)
        baked = source.copy()
        baked[..., :3] = 100
        self.assertIn("Very dark", meshinspect.texture(baked, source)["flags"][0])

    def test_darkening_preserves_gain_matched_detail(self):
        dark = self.clean.copy()
        dark[..., :3] //= 4
        report = meshinspect.texture(dark, self.clean)
        self.assertEqual(report["flags"], ["Very dark unlit colour; check the source and bake"])
        detail = report["edge_strength"]["horizontal"]
        self.assertAlmostEqual(detail["candidate_gain_matched"], detail["reference"])
        dark[..., :3] = 1
        report = meshinspect.texture(dark, self.clean)
        self.assertEqual(report["flags"], ["Very dark unlit colour; check the source and bake"])
        self.assertIsNone(report["edge_strength"]["horizontal"]["candidate_gain_matched"])

    def test_mismatched_and_fully_transparent_crops(self):
        with self.assertRaisesRegex(ValueError, "same dimensions"):
            meshinspect.texture(self.clean, self.clean[:1])
        transparent = np.zeros_like(self.clean)
        with self.assertRaisesRegex(ValueError, "no opaque texels"):
            meshinspect.texture(transparent)
        with self.assertRaisesRegex(ValueError, "no opaque pixels in common"):
            meshinspect.texture(self.clean, transparent)


if __name__ == "__main__":
    unittest.main()
