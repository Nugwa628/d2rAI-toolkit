"""The registered `refine` phase through the runner (assetkit.monster3d.run): skip on unchanged inputs, re-run on a changed
spec, <work>/mesh.npz written for the qa mesh gate, and the gate failing closed on an open mesh. Blender and the glb reader
are faked; no game files."""
import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

try:
    import numpy as np
    import PIL  # noqa: F401
except ImportError as _e:
    raise unittest.SkipTest("the refine phase needs numpy and Pillow: %s" % _e)

from assetkit.monster3d import meshmath, refine, run
from PIL import Image

TET_V = np.array([[0, 0, 0], [1, 0, 0], [0, 1, 0], [0, 0, 1]], np.float32)
TET_F = np.array([[0, 2, 1], [0, 1, 3], [0, 3, 2], [1, 2, 3]], np.int32)


class RefinePhase(unittest.TestCase):
    def setUp(self):
        self.t = tempfile.TemporaryDirectory()
        self.w = Path(self.t.name)
        (self.w / "concept").mkdir()
        (self.w / "concept" / "front.png").write_bytes(b"sheet")
        for n in ("hold.png", "readability.png"):            # the approval covers hold and readability (#562)
            Image.new("RGB", (1, 1)).save(self.w / "concept" / n)   # and they must open as images (#579)
        (self.w / "body.glb").write_bytes(b"glb")
        self.spec(2.0)
        run.approve(self.w)
        self.calls, self.faces = 0, TET_F

    def tearDown(self):
        self.t.cleanup()

    def spec(self, height):
        (self.w / "refine.json").write_text(json.dumps({"body": "body.glb", "height": height, "tris": 100}))

    def blender(self, argv, **kw):
        self.calls += 1
        np.savez(argv[-1], verts=TET_V, faces=self.faces, uv=np.zeros((4, 2), np.float32))
        return SimpleNamespace(returncode=0, stderr="", stdout='GATE {"budget": 100, "floor": 0.0}\n')

    def go(self):
        with mock.patch.object(refine.subprocess, "run", self.blender), \
                mock.patch.object(meshmath, "read_glb", lambda p: (TET_V, TET_F)), \
                mock.patch.object(meshmath, "normalise", lambda v, *a, **k: v):
            return run.run(self.w, only="refine")

    def test_registered_phase_writes_mesh_skips_and_reruns(self):
        self.assertEqual(self.go(), 0)
        with np.load(self.w / "mesh.npz") as z:
            self.assertEqual((z["verts"].shape, z["faces"].shape), ((4, 3), (4, 3)))
        self.assertEqual(json.loads((self.w / run.STATE).read_text())["refine"]["gate"], "ok")
        self.go()
        self.assertEqual(self.calls, 1)                        # same inputs and outputs: skipped
        self.spec(3.0)
        self.go()
        self.assertEqual(self.calls, 2)                        # changed spec: re-run

    def test_open_mesh_fails_the_gate(self):
        self.faces = TET_F[:3]
        self.assertEqual(self.go(), 1)
        self.assertIn("mesh gate", json.loads((self.w / run.STATE).read_text())["refine"]["gate"])

    def test_missing_spec_stops_with_a_line(self):
        (self.w / "refine.json").unlink()
        with mock.patch("sys.stderr", new_callable=__import__("io").StringIO) as err:
            self.assertEqual(self.go(), 1)
        self.assertIn("STOP refine: ValueError: no refine.json", err.getvalue())
        self.assertIn("did not finish", refine.gate(SimpleNamespace(dir=self.w)))

    def with_part(self, **part):
        (self.w / "refine.json").write_text(json.dumps({"body": "body.glb", "height": 2.0, "tris": 100, "parts": [
            {"glb": "hand.glb", "crop": "hand.png", "box": [0, 0, 1, 1], **part}]}))

    def stop_line(self, read_glb=lambda p: (TET_V, TET_F)):
        with mock.patch("sys.stderr", new_callable=__import__("io").StringIO) as err, \
                mock.patch.object(refine.subprocess, "run", self.blender), \
                mock.patch.object(meshmath, "read_glb", read_glb), \
                mock.patch.object(meshmath, "normalise", lambda v, *a, **k: v):
            self.assertEqual(run.run(self.w, only="refine"), 1)
        return err.getvalue()

    def test_open_part_is_refused_before_blender(self):
        self.with_part()
        err = self.stop_line(lambda p: (TET_V, TET_F[:3]) if "hand" in str(p) else (TET_V, TET_F))
        self.assertIn("STOP refine: ValueError: part 0 (hand.glb) has 3 open edges", err)
        self.assertEqual(self.calls, 0)

    def test_limb_part_makes_the_donor_rig_when_missing(self):
        self.with_part(chain="arm_R")
        self.assertIn(self.w / "rig" / "rig.json", refine.inputs(SimpleNamespace(dir=self.w)))
        from assetkit.monster3d import phases
        with mock.patch.object(phases, "_author", side_effect=RuntimeError("author rig ran")) as au:
            self.assertIn("RuntimeError: author rig ran", self.stop_line())
        self.assertEqual(au.call_args[0][1:], ("rig", self.w / "rig" / "rig.json"))
        self.assertEqual(self.calls, 0)

    def test_blender_timeout_stops(self):
        def slow(argv, **kw):
            raise refine.subprocess.TimeoutExpired(argv, kw["timeout"])
        s = json.loads((self.w / "refine.json").read_text())
        s["blender_timeout"] = 5
        (self.w / "refine.json").write_text(json.dumps(s))
        self.blender = slow
        self.assertIn("Blender did not finish in 5 s", self.stop_line())

    def test_failed_run_leaves_no_stale_mesh(self):
        self.assertEqual(self.go(), 0)
        (self.w / "refine" / "part_3.npz").write_bytes(b"old")
        boom = mock.Mock(side_effect=RuntimeError("Blender failed"))
        with mock.patch.object(refine.subprocess, "run", boom), \
                mock.patch.object(meshmath, "read_glb", lambda p: (TET_V, TET_F)), \
                mock.patch.object(meshmath, "normalise", lambda v, *a, **k: v):
            self.spec(3.0)                                      # a changed spec: the phase re-runs and fails
            self.assertEqual(run.run(self.w, only="refine"), 1)
        self.assertFalse((self.w / "mesh.npz").exists())
        self.assertFalse((self.w / "refine" / "report.json").exists())
        self.assertFalse((self.w / "refine" / "part_3.npz").exists())

    def test_stretch_gate(self):
        self.assertEqual(self.go(), 0)
        f = self.w / "refine" / "report.json"
        rep = json.loads(f.read_text())
        rep["parts"] = [{"iou": 0.9, "turn": 0, "ok": True, "scale_x": 2.0, "scale_y": 1.0, "scale_z": 1.0, "stretch": 2.0}]
        f.write_text(json.dumps(rep))
        w = SimpleNamespace(dir=self.w)
        self.assertIn("stretched 2.00x", refine.gate(w))
        s = json.loads((self.w / "refine.json").read_text())
        s["max_stretch"] = 2.5
        (self.w / "refine.json").write_text(json.dumps(s))
        self.assertIsNone(refine.gate(w))


if __name__ == "__main__":
    unittest.main()
