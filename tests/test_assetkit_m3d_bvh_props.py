"""Synthetic bind-space fixtures for rigid mesh props, independent of Blender."""
import json
import os
import shutil
import subprocess
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

try:
    import numpy as np
except ImportError as exc:
    raise unittest.SkipTest("assetkit needs numpy") from exc

from assetkit.monster3d import bvh_props as bp, phases, refine, rigfit


class Props(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.path = self.root / "panel.npz"
        self.v = np.array([[0., 0, 0], [2., 0, 0], [0., 2, 0]])
        np.savez(self.path, verts=self.v, faces=[[0, 1, 2]])
        self.prop = dict(mode="bvh", mesh=str(self.path), bone="hand", max_distance=.125)
        self.joints = {"hand": {}, "other": {}, "arm": {"head": [0, .5, .125], "tail": [2, .5, .125]}}

    def test_panel_forearm_pauldron_and_body(self):
        panel = np.vstack([self.v, [.5, .5, 0], [.25, .25, .03125]])
        body = [[1.75, 1.75, 0], [.25, .5, .125], [.5, .5, .09375], [3, 3, 3]]
        points = np.vstack([panel, body])
        # A padded box captures the pauldron and both forearm vertices.
        self.assertTrue(((points[:-1] >= [0, 0, -.125]) & (points[:-1] <= [2, 2, .125])).all())
        prop = dict(self.prop, guard_bones=["arm"])
        match, = bp.match_props(points, [prop], self.joints)
        rows = [{"hand": .2, "arm": .8} for _ in panel] + [
            {"shoulder": 1.}, {"hand": .5, "arm": .5}, {"hand": 1.}, {"spine": 1.}]
        bp.assign_rigid(rows, [match])
        self.assertEqual(rows[:5], [{"hand": 1.}] * 5)
        self.assertEqual(rows[5:], [{"shoulder": 1.}, {"arm": 1.}, {"arm": 1.}, {"spine": 1.}])
        self.assertEqual(bp.report(rows, match), dict(bone="hand", assigned_count=5, split_verts=0,
                                                      leaked_guard_verts=0, max_assigned_distance=.03125))
        rows[0] = rows[6] = {"arm": .75, "hand": .25}
        self.assertEqual(bp.report(rows, match)["split_verts"], 1)
        self.assertEqual(bp.report(rows, match)["leaked_guard_verts"], 1)

    def test_clearance_and_exact_tie(self):
        p = [[.5, .5, .0625], [.5, .5, .03125], [.5, .5, 0]]
        prop = dict(self.prop, guard_bones=["arm"])
        for margin, expected in [(0, [False, True, True]), (.0625, [False, False, True])]:
            m, = bp.match_props(p, [dict(prop, body_clearance=margin)], self.joints)
            self.assertEqual(m.assigned.tolist(), expected)

    def test_face_edge_corner_and_cutoff(self):
        points = [[.5, .5, .125], [.5, .5, .125001], [1.05, 1.05, 0], [-.05, -.05, 0], [2, 2, 0]]
        np.testing.assert_allclose(bp.distances(points, self.prop),
                                   [.125, np.inf, np.sqrt(.005), np.sqrt(.005), np.inf])

    def test_hierarchy_and_degenerate_face(self):
        v = np.vstack([self.v + [i * 4, 0, 0] for i in range(80)])
        f = np.arange(len(v)).reshape(-1, 3)
        np.savez(self.path, verts=v, faces=np.vstack([f, [0, 0, 0]]))
        np.testing.assert_allclose(bp.distances(v + [0, 0, .1], self.prop), .1)

    def test_multiple_props_closest_and_stable_tie(self):
        matrix = np.eye(4)
        matrix[2, 3] = .125
        second = dict(mesh=self.path, bone="other", max_distance=.125, transform=matrix)
        points = [[.1, .1, z] for z in [0, .0625, .1, .125]]
        matches = bp.match_props(points, [self.prop, second], self.joints)
        rows = [{} for _ in points]
        bp.assign_rigid(rows, matches)
        self.assertEqual(rows, [{"hand": 1.}] * 2 + [{"other": 1.}] * 2)

    def test_glb_axes_before_bind_transform(self):
        m = np.eye(4)
        m[1, 3] = 1
        with patch("assetkit.monster3d.meshmath.read_glb", return_value=(self.v, np.array([[0, 1, 2]]))):
            prop = dict(self.prop, mesh="sample.glb", transform=m)
            np.testing.assert_allclose(bp.distances([[.5, 1, .5], [.5, 0, .5]], prop), [0, np.inf])

    def test_bad_mesh_and_options(self):
        for changes in ({"mesh": ""}, {"max_distance": -1}, {"body_clearance": -1},
                        {"bone": "missing"}, {"guard_bones": ["missing"]}, {"guard_bones": ["hand"]}):
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                bp.match_props(self.v, [dict(self.prop, **changes)], self.joints)
        with self.assertRaises(FileNotFoundError):
            bp.distances(self.v, dict(self.prop, mesh=self.root / "missing.glb"))
        np.savez(self.path)
        with self.assertRaisesRegex(ValueError, "verts and faces"):
            bp.distances(self.v, self.prop)
        np.savez(self.path, verts=self.v, faces=[])
        with self.assertRaisesRegex(ValueError, "empty"):
            bp.distances(self.v, self.prop)

    def test_blender_stored_weights(self):
        blender = os.environ.get("ASSETKIT_M3D_BLENDER") or shutil.which("blender")
        if not blender:
            self.skipTest("set ASSETKIT_M3D_BLENDER for native weight verification")
        script = """
import sys, bpy
sys.path.insert(0, sys.argv[-2])
from assetkit.monster3d.blender.rig_bl import apply_mesh_props, bvh_props
points = [[.25, .5, 0], [.25, .5, .125], [2, 2, 0]]
prop = dict(mesh=sys.argv[-1], bone="hand", max_distance=.125, guard_bones=["arm"])
joints = {"hand": {}, "arm": {"head": [0, .5, .125], "tail": [2, .5, .125]}}
matches = bvh_props.match_props(points, [prop], joints, blender=True)
mesh = bpy.data.meshes.new("fixture")
mesh.from_pydata(points, [], [[0, 1, 2]])
body = bpy.data.objects.new("fixture", mesh)
for bone in joints:
    body.vertex_groups.new(name=bone).add([0, 1, 2], .5, "REPLACE")
dominant = [None, None, None]
report, = apply_mesh_props(body, matches, dominant)
assert dominant == ["hand", "arm", None], dominant
assert body.vertex_groups["arm"].weight(1) == 1
assert body.vertex_groups["hand"].weight(2) == .5
assert report["assigned_count"] == 1 and report["split_verts"] == report["leaked_guard_verts"] == 0, report
"""
        run = subprocess.run([blender, "-b", "--factory-startup", "--python-exit-code", "1", "--python-expr",
                              script, "--", str(Path(__file__).resolve().parents[1]), str(self.path)],
                             capture_output=True, text=True, timeout=120)
        self.assertEqual(run.returncode, 0, run.stdout + run.stderr)

    def test_relative_inputs_and_rig_regions(self):
        if __package__:
            from .test_assetkit_m3d_rigfit import BIPED, MESH
        else:  # unittest discover tests
            from test_assetkit_m3d_rigfit import BIPED, MESH
        c = rigfit.classify(BIPED)
        prop = dict(self.prop, mesh=self.path.name, bone="L_Wrist", max_distance=.001)
        box = {"chain": "arm_R", "box": [[-5, -5, -5], [-4, -4, -4]]}
        spec = {"body": "body.glb", "tris": 300, "props": [prop, box]}
        (self.root / "refine.json").write_text(json.dumps(spec))
        w = SimpleNamespace(dir=self.root)
        self.assertIn(self.path, phases.rig_inputs(w))
        self.assertIn(self.path, refine.inputs(w))
        lm = rigfit.measure_landmarks(MESH, BIPED, c, props=spec["props"], prop_dir=self.root)
        self.assertEqual(json.loads(json.dumps(lm))["props"][0]["chain"], "arm_L")
        joints = rigfit.fit_joints(BIPED, c, lm, MESH)
        self.assertEqual(len(rigfit.prop_bones(c, lm, joints)), 1)
        vertices = np.vstack([MESH, [1., .5, 0], [-4.5, -4.5, -4.5]])
        self.assertEqual(rigfit.regions(vertices, c, lm, joints)[-2:].tolist(), ["arm_L", "arm_R"])
        c["bones"]["L_Wrist"].update(chain=None, follows=None)
        with self.assertRaisesRegex(ValueError, "L_Wrist.*no donor chain"):
            rigfit.measure_landmarks(MESH, BIPED, c, props=[prop], prop_dir=self.root)
