"""Native clip and weight helpers behind fidelity weights --max-hops after --smooth (fidelity.trim_hops),
native.bind_lock (reapply.lock_at_bind) and native.ground (clips.ground_lift). Synthetic data."""
import unittest

try:
    import numpy as np
except ImportError as _e:
    raise unittest.SkipTest("assetkit needs numpy (assetkit/requirements.txt): %s" % _e)

from assetkit.monster3d import clips, fidelity, reapply


class TrimHops(unittest.TestCase):
    def test_far_weight_dropped_after_smoothing(self):
        parent = {"pelvis": None, "spine": "pelvis", "R_UpperArm": "spine", "R_ForeArm": "R_UpperArm",
                  "R_Thigh": "pelvis", "robe": "pelvis"}
        names = ["R_ForeArm", "R_UpperArm", "R_Thigh", "robe"]
        # smoothing spread a little forearm weight onto a robe vertex beside it, and some thigh onto an arm vertex
        W = np.array([[0.1, 0.0, 0.0, 0.9], [0.6, 0.3, 0.1, 0.0], [0.5, 0.5, 0.0, 0.0]])
        n = fidelity.trim_hops(W, names, parent, 2)
        self.assertEqual(n, 2)
        np.testing.assert_allclose(W[0], [0, 0, 0, 1])                  # forearm is 3 hops from the robe
        np.testing.assert_allclose(W[1], [2 / 3, 1 / 3, 0, 0])           # the thigh is 4 hops from the forearm
        np.testing.assert_allclose(W[2], [0.5, 0.5, 0, 0])               # 1 hop: kept

    def test_rows(self):
        parent = {"pelvis": None, "R_Thigh": "pelvis", "R_Calf": "R_Thigh", "R_Foot": "R_Calf", "spine": "pelvis"}
        W = np.array([[0.2, 0.8], [0.2, 0.8]])
        self.assertEqual(fidelity.trim_hops(W, ["R_Foot", "spine"], parent, 2, rows=[1]), 1)
        np.testing.assert_allclose(W, [[0.2, 0.8], [0, 1]])


def rot(axis, deg):
    a = np.radians(deg)
    c, s = np.cos(a), np.sin(a)
    i, j = [(1, 2), (2, 0), (0, 1)]["xyz".index(axis)]
    M = np.eye(4)
    M[i, i] = M[j, j] = c
    M[i, j], M[j, i] = -s, s
    return M


class BindLock(unittest.TestCase):
    def test_weapon_keeps_world_orientation(self):
        rel = rot("x", 90)
        rel[:3, 3] = (0, 0.1, 0)                         # the weapon's bind in the hand's frame
        hand = rot("z", 30)
        hand[:3, 3] = (0.4, 0, 1.2)
        weapon = hand @ rot("y", 80) @ rel               # the donor keys the weapon turned in the fist
        new = reapply.lock_at_bind(hand, weapon, rel)
        np.testing.assert_allclose((new @ rel)[:3, :3], weapon[:3, :3], atol=1e-12)
        np.testing.assert_allclose(new[:3, 3], hand[:3, 3])


class GroundLift(unittest.TestCase):
    def test_lift(self):
        lift = clips.ground_lift([0.0] * 5 + [-1.0] * 3 + [0.2] * 5)
        self.assertEqual(lift[:2], [0.0, 0.0])
        self.assertTrue(all(x >= 1.0 for x in lift[5:8]))                # never under the floor
        self.assertGreater(lift[3], 0)                                   # eases in before the sink
        self.assertGreater(lift[9], 0)                                   # and out after it
        self.assertEqual(lift[-1], 0.0)


GROUND_BL = r"""
import sys, math
import bpy
from mathutils import Matrix
sys.path.insert(0, sys.argv[sys.argv.index("--") + 1])
import clips_bl as C
bpy.ops.wm.read_factory_settings(use_empty=True)
arm = bpy.data.armatures.new("rig"); rig = bpy.data.objects.new("rig", arm); bpy.context.scene.collection.objects.link(rig)
bpy.context.view_layer.objects.active = rig; bpy.ops.object.mode_set(mode="EDIT")
def eb(n, h, t, p=None):
    b = arm.edit_bones.new(n); b.head, b.tail = h, t
    if p: b.parent = arm.edit_bones[p]
eb("root", (0, 0, 0), (0, 0, .2)); eb("hips", (0, 0, 1), (0, 0, 1.3), "root")
eb("hand", (.5, 0, 1.2), (.6, 0, 1.2), "hips"); eb("weapon", (.6, 0, 1.2), (.6, 0, 2.0), "hand")
eb("cloth", (0, .2, 1), (0, .2, .6), "hips")
bpy.ops.object.mode_set(mode="OBJECT")
bpy.ops.mesh.primitive_cube_add(size=1, location=(0, 0, 1)); me = bpy.context.object
me.vertex_groups.new(name="hips").add(list(range(len(me.data.vertices))), 1.0, "REPLACE")
me.modifiers.new("a", "ARMATURE").object = rig
for pb in rig.pose.bones: pb.rotation_mode = "QUATERNION"
act = bpy.data.actions.new("death"); C.use_action(rig, act)
for f, ang in ((0, 0), (10, 90)):      # the body sinks 1 (bottom at -0.5) and only its own keys are at 0 and 10
    rig.pose.bones["hips"].location = (0, -1.0, 0)
    rig.pose.bones["weapon"].rotation_quaternion = Matrix.Rotation(math.radians(ang), 4, "X").to_quaternion()
    for n in ("hips", "weapon"):
        for c in ("location", "rotation_quaternion"):
            rig.pose.bones[n].keyframe_insert(c, frame=f)
for f in range(11):                    # a secondary chain keyed on every frame: frames where hips has no key
    rig.pose.bones["cloth"].rotation_quaternion = Matrix.Rotation(math.radians(f), 4, "X").to_quaternion()
    rig.pose.bones["cloth"].keyframe_insert("rotation_quaternion", frame=f)
want = {}
for f in (0, 5, 10):
    C._at(f); want[f] = rig.pose.bones["weapon"].matrix.to_3x3().copy()
C.bind_lock(rig, act, ["weapon"])
lift = C.ground_native(rig, act, [me])
lows, turn = [], 0.0
for f in range(11):
    C._at(f); bpy.context.view_layer.update()
    ev = me.evaluated_get(bpy.context.evaluated_depsgraph_get()); m = ev.to_mesh()
    lows.append(min((ev.matrix_world @ v.co).z for v in m.vertices)); ev.to_mesh_clear()
    if f in want:
        d = rig.pose.bones["weapon"].matrix.to_3x3() - want[f]
        turn = max([turn] + [abs(x) for r in d for x in r])
print("RESULT %.6f %.6f %.6f %.6f %.6f" % (lift, min(lows), max(lows), turn, rig.pose.bones["root"].location.length))
"""


def blender_exe():
    import os
    import shutil
    return os.environ.get("ASSETKIT_M3D_BLENDER") or shutil.which("blender")


@unittest.skipUnless(blender_exe(), "no Blender (set ASSETKIT_M3D_BLENDER or put blender on PATH)")
class NativeGroundBlender(unittest.TestCase):
    def test_no_stacking_on_frames_without_root_child_keys(self):
        import subprocess
        import tempfile
        from pathlib import Path
        bl = Path(__file__).resolve().parents[1] / "assetkit" / "monster3d" / "blender"
        with tempfile.TemporaryDirectory() as tmp:
            script = Path(tmp) / "ground_bl.py"
            script.write_text(GROUND_BL, encoding="utf-8")
            out = subprocess.run([blender_exe(), "-b", "--factory-startup", "--python", str(script), "--", str(bl)],
                                 capture_output=True, text=True, timeout=300).stdout
        line = next((x for x in out.splitlines() if x.startswith("RESULT")), None)
        self.assertIsNotNone(line, out[-2000:])
        lift, lo, hi, turn, root = (float(x) for x in line.split()[1:])
        self.assertAlmostEqual(lift, 0.5, places=3)
        self.assertAlmostEqual(lo, 0.0, places=3)       # on the floor in every frame,
        self.assertAlmostEqual(hi, 0.0, places=3)       # never lifted twice where only the secondary chain is keyed
        self.assertLess(turn, 1e-4)                     # bind_lock: the weapon keeps its world orientation
        self.assertLess(root, 1e-9)                     # the lift is on root's children, not root


if __name__ == "__main__":
    unittest.main()
