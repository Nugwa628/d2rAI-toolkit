"""assetkit.monster3d.reapply (clips onto a re-bound master): the retarget maths, and with Blender (ASSETKIT_M3D_BLENDER
or `blender` on PATH) clips_bl.py dump / reapply on two rest poses of one skeleton."""
import json
import math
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
    raise unittest.SkipTest("assetkit.monster3d.reapply needs numpy: %s" % _e)

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from assetkit.monster3d import reapply  # noqa: E402

BL = ROOT / "assetkit" / "monster3d" / "blender"


def rot(axis, deg):
    a = math.radians(deg)
    c, s = math.cos(a), math.sin(a)
    R = {"x": [[1, 0, 0], [0, c, -s], [0, s, c]], "y": [[c, 0, s], [0, 1, 0], [-s, 0, c]],
         "z": [[c, -s, 0], [s, c, 0], [0, 0, 1]]}[axis]
    return np.array(R, float)


def M(R=None, t=(0, 0, 0)):
    m = np.eye(4)
    if R is not None:
        m[:3, :3] = R
    m[:3, 3] = t
    return m


NAMES, PARENT = ["root", "upper", "fore"], [-1, 0, 1]
# arm straight out along +x, bones 1 long
BIND_A = [M(t=(0, 1, 0)), M(t=(0.2, 1, 0)), M(t=(1.2, 1, 0))]
# the remade rest: upper arm hanging down (turned -90 about z) and 1.5 long
RD = rot("z", -90)
BIND_B = [M(t=(0, 1, 0)), M(RD, (0.2, 1, 0)), M(RD, (0.2, -0.5, 0))]


def pose(bind, angles):
    """Worlds of the chain with each bone turned about z by angles[i] from its own bind, locals kept."""
    W = []
    for i, p in enumerate(PARENT):
        lb = bind[i] if p < 0 else np.linalg.inv(bind[p]) @ bind[i]
        loc = lb @ M(rot("z", angles[i]))
        W.append(loc if p < 0 else W[p] @ loc)
    return np.array(W)


class Retarget(unittest.TestCase):
    def test_same_bind_comes_back_unchanged(self):
        src = np.array([pose(BIND_A, (0, 30 * f, -20 * f)) for f in range(5)])
        out = reapply.retarget(NAMES, PARENT, BIND_A, src, NAMES, PARENT, BIND_A)
        self.assertTrue(np.allclose(out, src, atol=1e-9))

    def test_other_rest_keeps_world_rotation_and_target_lengths(self):
        src = np.array([pose(BIND_A, (0, 40, -60))])
        out = reapply.retarget(NAMES, PARENT, BIND_A, src, NAMES, PARENT, BIND_B)[0]
        for i in range(3):
            self.assertTrue(np.allclose(out[i][:3, :3], src[0][i][:3, :3], atol=1e-9))
        k = reapply.size(np.array(BIND_B), PARENT) / reapply.size(np.array(BIND_A), PARENT)
        # the forearm sits the target's upper-arm length from the elbow along the posed upper arm's own bind offset
        lb = (np.linalg.inv(BIND_B[1]) @ BIND_B[2])[:3, 3]
        self.assertTrue(np.allclose(out[2][:3, 3], out[1][:3, 3] + out[1][:3, :3] @ lb, atol=1e-9))
        self.assertAlmostEqual(np.linalg.norm(out[2][:3, 3] - out[1][:3, 3]), 1.5)
        self.assertGreater(k, 0)

    def test_source_offset_change_carries_over_scaled(self):
        src = pose(BIND_A, (0, 0, 0))
        src[0][:3, 3] += (0, -0.3, 0)        # the root dips
        src[1:] = [src[0] @ np.linalg.inv(BIND_A[0]) @ m for m in BIND_A[1:]]
        out = reapply.retarget(NAMES, PARENT, BIND_A, [src], NAMES, PARENT, BIND_B)[0]
        k = reapply.size(np.array(BIND_B), PARENT) / reapply.size(np.array(BIND_A), PARENT)
        self.assertTrue(np.allclose(out[0][:3, 3], np.array(BIND_B[0])[:3, 3] + k * np.array([0, -0.3, 0])))

    def test_pose_only_rebind_keeps_root_travel(self):
        # the chain folded at the elbow, both bones still 1 long: same size, so a 0.30 root dip stays 0.30
        fold = [M(t=(0, 1, 0)), M(t=(0.2, 1, 0)), M(rot("z", 90), (1.2, 1, 0))]
        self.assertAlmostEqual(reapply.size(np.array(fold), PARENT), reapply.size(np.array(BIND_A), PARENT))
        src = pose(BIND_A, (0, 0, 0))
        src[0][:3, 3] += (0, -0.3, 0)
        out = reapply.retarget(NAMES, PARENT, BIND_A, [src], NAMES, PARENT, fold)[0]
        self.assertAlmostEqual(out[0][1, 3], 1 - 0.3)

    def test_local_scale_and_merged_frames(self):
        S = np.ones((1, 3, 3))
        S[0][1] = (1.2, 1, 1)
        ls = reapply.local_scale(NAMES, S, NAMES + ["extra"])
        self.assertTrue(np.allclose(ls[0][1], (1.2, 1, 1)) and np.allclose(ls[0][0], 1) and np.allclose(ls[0][3], 1))
        self.assertEqual(reapply.merge_frames([0, 1, 2], [0.5, 0.50004, 2.0000001]), [0.0, 0.5, 0.50004, 1.0, 2.0])

    def test_donor_sampling_ends_on_the_clip_end(self):
        self.assertEqual(list(reapply.sample_frames(0.97, 25)), [float(i) for i in range(25)] + [24.25])
        self.assertEqual(list(reapply.sample_frames(0.96, 25)), [float(i) for i in range(25)])

    def test_missing_source_bone_stays_at_bind(self):
        src = np.array([pose(BIND_A, (0, 30, 0))[:2]])
        out = reapply.retarget(NAMES[:2], PARENT[:2], BIND_A[:2], src, NAMES, PARENT, BIND_A)[0]
        self.assertTrue(np.allclose(out[2], out[1] @ np.linalg.inv(BIND_A[1]) @ BIND_A[2]))

    def test_hemisphere_and_source_file(self):
        q = reapply.hemisphere([[0, 0, 0, 1], [0, 0, 0.1, -0.99], [0, 0, 0.2, -0.98]])
        self.assertTrue((q[:, 3] > 0).all())
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "s.npz"
            reapply.save_source(p, NAMES, PARENT, BIND_A, {"walk": ([0, 1], np.array([BIND_A, BIND_A]))})
            n, par, b, clips = reapply.load_source(p)
            self.assertEqual((n, par, sorted(clips)), (NAMES, PARENT, ["walk"]))
            self.assertEqual(clips["walk"][1].shape, (2, 3, 4, 4))
            self.assertIsNone(clips["walk"][2])                              # no scale channels saved
            reapply.save_source(p, NAMES, PARENT, BIND_A, {"walk": ([0, 1], np.array([BIND_A, BIND_A]), np.ones((2, 3, 3)))})
            self.assertEqual(reapply.load_source(p)[3]["walk"][2].shape, (2, 3, 3))


def blender_exe():
    b = os.environ.get("ASSETKIT_M3D_BLENDER") or shutil.which("blender")
    return b if b and Path(b).is_file() else None


ANIMATE = r'''
import bpy, sys, math
from mathutils import Quaternion
a = sys.argv[sys.argv.index("--") + 1:]
rig = bpy.data.objects["rig"]; rig.animation_data_create()
act = bpy.data.actions.new("swing"); act.use_fake_user = True; rig.animation_data.action = act
if act.slots: rig.animation_data.action_slot = act.slots[0]
for f in range(0, 9):
    for n, ax, k in (("upper", (0, 0, 1), 10), ("fore", (1, 0, 0), -15)):
        pb = rig.pose.bones[n]; pb.rotation_mode = "QUATERNION"
        pb.rotation_quaternion = Quaternion(ax, math.radians(k * f)); pb.keyframe_insert("rotation_quaternion", frame=f)
half = act.copy(); half.name = "half"; half.use_fake_user = True
half.use_frame_range = True; half.frame_range = (0.5, 8.5)           # a fractional range keeps its timing
grow = bpy.data.actions.new("grow"); grow.use_fake_user = True; rig.animation_data.action = grow
if grow.slots: rig.animation_data.action_slot = grow.slots[0]
for f, v in ((0, 1.0), (4, 1.2)):                                   # a non-uniform parent scale under a turned child
    pb = rig.pose.bones["upper"]; pb.scale = (v, 1, 1); pb.keyframe_insert("scale", frame=f)
    fb = rig.pose.bones["fore"]; fb.rotation_mode = "QUATERNION"
    fb.rotation_quaternion = Quaternion((0, 0, 1), math.radians(45 * f / 4)); fb.keyframe_insert("rotation_quaternion", frame=f)
pb.scale = (1, 1, 1); fb.rotation_quaternion = (1, 0, 0, 0)
mid = bpy.data.actions.new("mid"); mid.use_fake_user = True; rig.animation_data.action = mid   # a key between frames
if mid.slots: rig.animation_data.action_slot = mid.slots[0]
pb = rig.pose.bones["root"]
for f, y in ((0, 0.0), (0.5, 2.0), (1, 0.0)):
    pb.location = (0, y, 0); pb.keyframe_insert("location", frame=f)
pb.location = (0, 0, 0)
fb = rig.pose.bones["fore"]; fb.rotation_mode = "QUATERNION"                       # a key 0.00004 after the root's
for f, k in ((0, 0), (0.505, 30), (1, 0)):                          # 0.005 after: keyframe_insert would merge it
    fb.rotation_quaternion = Quaternion((1, 0, 0), math.radians(k)); fb.keyframe_insert("rotation_quaternion", frame=f)
fb.rotation_quaternion = (1, 0, 0, 0)
rig.animation_data.action = act
if act.slots: rig.animation_data.action_slot = act.slots[0]
bpy.ops.wm.save_mainfile()
'''

WORLDS = r'''
import bpy, sys, json
from mathutils import Matrix
a = sys.argv[sys.argv.index("--") + 1:]
C = Matrix(((1, 0, 0, 0), (0, 0, -1, 0), (0, 1, 0, 0), (0, 0, 0, 1))); CI = C.inverted()
rig = bpy.data.objects["rig"]; act = bpy.data.actions[a[1]]
for pb in rig.pose.bones:              # channels the action does not key: rest, as clips_bl.use_action does
    pb.location, pb.scale, pb.rotation_quaternion = (0, 0, 0), (1, 1, 1), (1, 0, 0, 0)
rig.animation_data.action = act
if act.slots: rig.animation_data.action_slot = act.slots[0]
out = {}
for f in [float(x) for x in a[2].split(",")]:
    bpy.context.scene.frame_set(int(f), subframe=f - int(f))
    out[f] = {b.name: [list(r) for r in CI @ rig.pose.bones[b.name].matrix @ Matrix([b["d2r_offset"][i * 4:i * 4 + 4] for i in range(4)])]
              for b in rig.data.bones}
open(a[0], "w").write(json.dumps(out))
'''


@unittest.skipUnless(blender_exe(), "no Blender (set ASSETKIT_M3D_BLENDER or put blender on PATH)")
class BlenderReapply(unittest.TestCase):
    def bl(self, blend, script, *args):
        head = [blender_exe(), "-b"] + ([str(blend)] if blend else ["--factory-startup"])
        r = subprocess.run(head + ["-noaudio", "--python-exit-code", "1", "--python", str(script), "--", *map(str, args)],
                           capture_output=True, text=True, timeout=600)
        self.assertEqual(r.returncode, 0, r.stdout[-2000:] + r.stderr[-2000:])
        return r

    def master(self, d, name, bind):
        rj = d / (name + ".json")
        rj.write_text(json.dumps({"bones": [{"name": n, "parent": p, "world": np.asarray(w).tolist()}
                                            for n, p, w in zip(NAMES, PARENT, bind)]}))
        self.bl(None, BL / "author_bl.py", "rig", rj, d / (name + ".blend"))
        return d / (name + ".blend")

    def worlds(self, d, blend, clip, frames="0,4,8"):
        (d / "w.py").write_text(WORLDS)
        self.bl(blend, d / "w.py", d / "w.json", clip, frames)
        return {float(f): {n: np.array(m) for n, m in v.items()} for f, v in json.loads((d / "w.json").read_text()).items()}

    def test_native_delta_plan_keys_target_rest_and_motion(self):
        with tempfile.TemporaryDirectory() as td:
            d = Path(td)
            target = self.master(d, "target", BIND_B)
            poses = [BIND_A, pose(BIND_A, (0, 25, 0))]
            reapply.save_source(d / "src.npz", NAMES, PARENT, BIND_A, {"walk": ([0, 25], poses)}, donor="fixture")
            (d / "native.py").write_text("""
import bpy, sys
sys.path.insert(0, sys.argv[-2])
from assetkit.monster3d.blender import clips_bl as bl
rig = bpy.data.objects["rig"]
rig.animation_data_create()
bones, offsets = bl.d2r_bones(rig)
src = bl.reapply.load_source(sys.argv[-1])
spec = {"native": {"orientation": "delta"}, "modes": {"WL": {"clip": "walk", "from": "walk", "hd_length": 1}}}
plan = bl.clips.native_plan(spec)["walk"]
act = bl.key_native(rig, bones, offsets, src, "walk", plan, set(), {})
bl.key_chain_donor(rig, bones, offsets, src, "walk", act, {"root"}, 1, False)
bpy.ops.wm.save_mainfile()
""")
            self.bl(target, d / "native.py", ROOT, d / "src.npz")
            worlds = self.worlds(d, target, "walk", "0,100")
            for name, bind in zip(NAMES, BIND_B):
                np.testing.assert_allclose(worlds[0][name], bind, atol=1e-5)
            np.testing.assert_allclose(worlds[100]["upper"][:3, :3], rot("z", -65), atol=1e-5)

    def test_dump_and_reapply_on_two_rest_poses(self):
        with tempfile.TemporaryDirectory() as td:
            d = Path(td)
            a, b = self.master(d, "a", BIND_A), self.master(d, "b", BIND_B)
            (d / "anim.py").write_text(ANIMATE)
            self.bl(a, d / "anim.py")
            self.bl(a, BL / "clips_bl.py", "dump", d / "src.npz")
            fr = reapply.load_source(d / "src.npz")[3]["half"][0]
            self.assertEqual((fr[0], fr[-1], len(fr)), (0.5, 8.5, 17))     # whole frames from 0.5 and the keys 1..8
            mid = [round(x, 5) for x in reapply.load_source(d / "src.npz")[3]["mid"][0]]
            self.assertIn(0.5, mid)
            self.assertIn(0.505, mid)                                       # distinct authored key times both kept
            src = self.worlds(d, a, "swing")
            # same rest pose: unchanged
            self.bl(a, BL / "clips_bl.py", "reapply", d / "src.npz", "--save", d / "a2.blend")
            same = self.worlds(d, d / "a2.blend", "swing")
            for f in src:
                for n in NAMES:
                    self.assertTrue(np.allclose(same[f][n], src[f][n], atol=1e-4), (f, n))
            # an animated scale and a key between frames survive the round trip
            for clip, frames in (("grow", "0,2,4"), ("mid", "0,0.5,0.505,1")):
                before, after = self.worlds(d, a, clip, frames), self.worlds(d, d / "a2.blend", clip, frames)
                for f in before:
                    for n in NAMES:
                        self.assertTrue(np.allclose(after[f][n], before[f][n], atol=1e-4), (clip, f, n))
            self.assertAlmostEqual(np.linalg.norm(before[0.5]["root"][:3, 3] - before[0.0]["root"][:3, 3]), 2.0, places=3)
            (d / "rng.py").write_text("import bpy\nprint('RANGE', tuple(bpy.data.actions['half'].frame_range))\n")
            self.assertIn("RANGE (0.5, 8.5)", self.bl(d / "a2.blend", d / "rng.py").stdout)
            # the other rest pose: every bone turned as the source's, the target's own lengths
            self.bl(b, BL / "clips_bl.py", "reapply", d / "src.npz", "--save", d / "b2.blend", "--actions", "swing")
            moved = self.worlds(d, d / "b2.blend", "swing")
            for f in src:
                for n in NAMES:
                    self.assertTrue(np.allclose(moved[f][n][:3, :3], src[f][n][:3, :3], atol=1e-4), (f, n))
                self.assertAlmostEqual(np.linalg.norm(moved[f]["fore"][:3, 3] - moved[f]["upper"][:3, 3]), 1.5, places=3)
            self.assertFalse(np.allclose(src[8]["upper"][:3, :3], src[0]["upper"][:3, :3], atol=1e-3))


if __name__ == "__main__":
    unittest.main()


class ChainRetarget(unittest.TestCase):
    """Two skeletons with different names and proportions: legs and a spine, the source's pelvis first on its spine."""

    @staticmethod
    def skel(names, heads, parent):
        import numpy as np
        B = []
        for h in heads:
            m = np.eye(4)
            m[:3, 3] = h
            B.append(m)
        return names, parent, np.array(B)

    def test_pelvis_maps_to_pelvis_and_motion_follows(self):
        import numpy as np
        # target: root -> pelvis -> spine0 -> spine1; pelvis -> legL (hip, knee)
        tn, tpar, tB = self.skel(["root", "pel", "sp0", "sp1", "hipL", "kneeL"],
                                 [(0, 0, 0), (0, 7, 0), (0, 8, 0), (0, 10, 0), (1, 7, 0), (1, 3.5, 0)], [-1, 0, 1, 2, 1, 4])
        # source: anim -> cog (pelvis, first on its spine) -> spine; cog -> thigh -> calf
        sn, spar, sB = self.skel(["anim", "cog", "s1", "s2", "thigh", "calf"],
                                 [(0, 0, 0), (0, 4, 0), (0, 5, 0), (0, 6, 0), (0.5, 4, 0), (0.5, 2, 0)], [-1, 0, 1, 2, 1, 4])
        tp = {"axial_C": ("axial", "C", [2, 3]), "leg_L": ("leg", "L", [4, 5])}
        sp = {"axial_C": ("axial", "C", [1, 2, 3]), "leg_L": ("leg", "L", [4, 5])}
        self.assertEqual(reapply.pelvis(tp, tpar), 1)
        self.assertEqual(reapply.pelvis(sp, spar), 1)
        bm = reapply.chain_map((sp, sB[:, :3, 3], spar), (tp, tB[:, :3, 3], tpar))
        self.assertEqual(bm[1], 1)                      # pelvis -> cog, not the static anim bone
        self.assertEqual((bm[2], bm[3]), (2, 3))
        self.assertEqual((bm[4], bm[5]), (4, 5))
        # the source thigh swings 90 degrees about z and the cog drops 1: the target thigh swings, the pelvis drops 7/4
        W = sB.copy()
        R = np.array([[0, -1, 0], [1, 0, 0], [0, 0, 1.0]])
        W[4][:3, :3] = R
        W[5][:3, :3] = R
        W[5][:3, 3] = W[4][:3, 3] + R @ (sB[5][:3, 3] - sB[4][:3, 3])
        W[1][:3, 3] += (0, -1, 0)
        out = reapply.chain_retarget(sB, spar, [W], tB, tpar, bm, (1, 1))[0]
        self.assertAlmostEqual(out[1][1, 3], 7 - 7 / 4)
        knee_dir = out[5][:3, 3] - out[4][:3, 3]
        self.assertTrue(np.allclose(knee_dir / np.linalg.norm(knee_dir), R @ np.array([0, -1.0, 0]), atol=1e-6))
        self.assertAlmostEqual(np.linalg.norm(knee_dir), 3.5)    # the target's own bone length
