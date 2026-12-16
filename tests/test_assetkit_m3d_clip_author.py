"""Offline clip authoring and donor safeguards. No Blender or game assets."""
import unittest

import numpy as np

from assetkit.monster3d import clip_author as author, clips, reapply


class Hermite(unittest.TestCase):
    def test_periodic_vector_wrap(self):
        def curve(t):
            return author.eval_periodic_hermite([0, .2, .7, 1], [[0, 3], [2, 2], [-1, 4], [0, 3]], t)
        np.testing.assert_array_equal(curve(0), curve(1))
        np.testing.assert_allclose(curve(-.2), curve(.8))
        h = 1e-7
        left, right = (curve(1) - curve(1-h))/h, (curve(h) - curve(0))/h
        self.assertGreater(abs(left[0]), 1)
        np.testing.assert_allclose(left, right, atol=2e-5)
        with self.assertRaisesRegex(ValueError, "endpoint"):
            author.eval_periodic_hermite([0, 1], [0, 1], .3)

    def test_uneven_segments_no_overshoot_and_c1(self):
        t = [0, .1, 3, 3.1, 5, 9]
        y = [0, 4, 4.1, -10, -10, 20]

        def curve(u):
            return author.eval_nonuniform_hermite(t, y, u)
        for i in range(len(t)-1):
            v = curve(np.linspace(t[i], t[i+1], 301))
            self.assertGreaterEqual(min(v), min(y[i:i+2]) - 1e-12)
            self.assertLessEqual(max(v), max(y[i:i+2]) + 1e-12)
        h = 1e-8
        for knot in t:
            left, right = (curve(knot)-curve(knot-h))/h, (curve(knot+h)-curve(knot))/h
            self.assertAlmostEqual(left, right, delta=1e-4)
        self.assertGreater((curve(.1+h)-curve(.1))/h, 0)
        with self.assertRaises(ValueError):
            author.eval_nonuniform_hermite([0, 1, 1], [1, 2, 3], .5)


class Walk(unittest.TestCase):
    def test_leg_ik(self):
        for f, d in [(-.35, .86), (.2, .63), (0, 1)]:
            hip, knee, ankle = author.solve_two_bone_leg_ik(f, d, .6, .4)
            self.assertGreaterEqual(knee, 0)
            self.assertAlmostEqual(hip + knee + ankle, 0)
            a = np.radians([hip, hip + knee])
            np.testing.assert_allclose([-np.sin(a) @ [.6, .4], np.cos(a) @ [.6, .4]], [f, d], atol=1e-12)
        for d in (.1, 1.01):
            with self.assertRaisesRegex(ValueError, "unreachable"):
                author.solve_two_bone_leg_ik(0, d, .6, .4)

    def test_symmetry_ground_and_closure(self):
        roles = ["cog", "pelvis", "spine", "chest"] + [
            joint + side for joint in ("thigh", "calf", "foot", "arm") for side in ("_L", "_R")]
        bones = {name: f"joint{i}" for i, name in enumerate(roles)}
        for axis in ("x", "y"):
            keys = author.build_symmetric_walk_cycle(bones, 60, knee_axis=axis, stance=.6)
            self.assertEqual(keys[0][1], keys[-1][1])
            for i, (t, pose, _) in enumerate(keys[:-1]):
                other = keys[(i + 30) % 60][1]
                for joint in ("thigh", "calf", "foot", "arm"):
                    a = pose[bones[joint+"_L"]]["rot"][0]
                    b = other[bones[joint+"_R"]]["rot"][0]
                    self.assertEqual(a[0], axis)
                    self.assertAlmostEqual(a[1], b[1])
                self.assertGreater(pose[bones["calf_L"]]["rot"][0][1], 0)
                # Compose local rotations in the same order as clips_bl.apply.
                pos = np.array([0, 0, 1.]) + pose[bones["cog"]]["loc"]
                rotation = pose[bones["pelvis"]]["rot"]
                for joint in ("thigh_L", "calf_L"):
                    rotation = pose[bones[joint]]["rot"] + rotation
                    pos += clips.rotate(rotation, (0, 0, -.5))
                if t <= .6:
                    self.assertAlmostEqual(pos[2], 0)
                    self.assertAlmostEqual(-pos[1] if axis == "x" else pos[0], .65 * (.3-t))
                else:
                    self.assertGreater(pos[2], 0)


class Swing(unittest.TestCase):
    def test_hit_frame_and_ready(self):
        bones = dict(zip(("pelvis", "torso", "shoulder", "elbow", "wrist"), "ABCDE"))
        ready = {"C": {"rot": [("z", 15)]}, "other": {"rot": [], "loc": (1, 0, 0)}}
        for frames, hit in ((16, 10), (12, 7), (20, 6)):
            keys = author.build_kinetic_melee_swing(bones, frames, hit, ready_pose=ready, samples_per_frame=50)
            self.assertEqual(keys[0], (0, ready, False))
            self.assertEqual(keys[-1], (1, ready, False))
            angles = np.array([[sum(d for _, d in p.get(b, {}).get("rot", [])) for b in bones.values()]
                               for _, p, _ in keys])
            speed = np.gradient(angles, axis=0, edge_order=2)
            self.assertTrue(np.all(np.diff(speed.argmax(axis=0)) > 0))
            blade_speed = abs(speed.sum(axis=1))
            self.assertEqual(blade_speed.argmax(), hit * 50)
            self.assertEqual(abs(np.gradient(angles[::50].sum(axis=1))).argmax(), hit)
            self.assertLess(abs(speed[0]).max(), .005)
            self.assertLess(abs(speed[-1]).max(), .005)
        with self.assertRaisesRegex(ValueError, "hit frame"):
            author.build_kinetic_melee_swing(bones, 16, 16)


    def test_custom_swing_and_overfast_recovery(self):
        names = ["cog", "torso", "shoulder", "elbow", "wrist"]
        bones = dict(zip(names, names))
        keys = author.build_kinetic_melee_swing(bones, 18, 9, axis="x", windup_deg=65, strike_deg=-55,
                                                 follow_deg=-75, half_width=2, joint_delay=.2, follow_frame=13)
        turns = [sum(d for s in p.values() for axis, d in s["rot"] if axis == "x") for _, p, _ in keys]
        self.assertEqual(np.gradient(turns).argmin(), 9 * 4)
        with self.assertRaisesRegex(ValueError, "blade speed"):
            author.build_kinetic_melee_swing(bones, 18, 9, follow_frame=17.9)


def rotation(deg):
    m = np.eye(4)
    c, s = np.cos(np.radians(deg)), np.sin(np.radians(deg))
    m[:2, :2] = [[c, -s], [s, c]]
    return m


class Donor(unittest.TestCase):
    def test_guard_and_bind_relative(self):
        names, parents = ["head", "arm"], [-1, -1]
        src = [rotation(0), rotation(15)]
        target = [rotation(156), rotation(85)]
        poses = np.array([src, [rotation(-20), rotation(40)]])
        args = (names, parents, src, poses, names, parents)
        with self.assertRaisesRegex(ValueError, "head 156.0.*arm 70.0.*delta"):
            reapply.retarget(*args, target, orientation="donor")
        np.testing.assert_allclose(reapply.retarget(*args, src, orientation="donor"), poses, atol=1e-12)
        out = reapply.retarget(*args, target, orientation="delta")
        np.testing.assert_allclose(out[0], target, atol=1e-12)
        np.testing.assert_allclose(out[1], [rotation(136), rotation(110)], atol=1e-12)

    def test_threshold_and_matching_by_name(self):
        source = [rotation(0), rotation(60)]
        target = [rotation(75), rotation(35)]
        args = (["a", "b"], source, ["b", "a"], target)
        reapply.guard_donor_orientations(*args)
        with self.assertRaisesRegex(ValueError, "a 35"):
            reapply.guard_donor_orientations(*args, threshold_deg=30)

    def test_guard_only_checks_keyed_bones(self):
        names = ["arm", "tail"]
        parents = [-1, -1]
        source = [rotation(90), rotation(0)]
        target = [rotation(0), rotation(0)]
        args = (names, parents, source, [source], names, parents, target)
        self.assertEqual(reapply.bind_pose_divergence(names, source, names, target, active={"tail"}), {"tail": 0})
        reapply.retarget(*args, orientation="donor", active={"tail"})
        with self.assertRaisesRegex(ValueError, "arm 90"):
            reapply.retarget(*args, orientation="donor", active={"arm"})

    def test_native_orientation_plan(self):
        spec = {"modes": {"WL": {"clip": "walk", "hd_length": 1, "from": "walk"}}}
        for mode in ("donor", "delta", "rebind"):
            spec["native"] = {"orientation": mode}
            self.assertEqual(clips.native_plan(spec)["walk"]["orientation"], mode)
        spec["native"]["orientation"] = "unknown"
        with self.assertRaisesRegex(ValueError, "native.orientation"):
            clips.native_plan(spec)
