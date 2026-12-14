"""assetkit.monster3d.rigfit: skeleton classification on two donor layouts and landmark measurement on a synthetic mesh.
The rigs are hand-made fixtures (names, parents, positions), not game data."""
import unittest

try:
    import numpy as np
except ImportError as _e:
    raise unittest.SkipTest("assetkit needs numpy (assetkit/requirements.txt): %s" % _e)

from assetkit.monster3d import rigfit


def make_rig(spec):
    """spec: [(name, parent name or None, (x, y, z) in D2R space: y up, facing +z)]."""
    names = [s[0] for s in spec]
    bones = []
    for n, p, (x, y, z) in spec:
        w = np.eye(4)
        w[:3, 3] = (x, y, z)
        bones.append({"name": n, "parent": names.index(p) if p else -1, "world": w.tolist()})
    return {"donor": "fixture", "bones": bones}


def mirror(spec):
    return [(n.replace("L_", "R_"), p and p.replace("L_", "R_"), (-x, y, z)) for n, p, (x, y, z) in spec]


LEG = [("L_Thigh", "pelvis", (.12, 1.0, 0)), ("L_Calf", "L_Thigh", (.12, .55, 0)), ("L_Foot", "L_Calf", (.12, .1, 0)),
       ("L_Toe_END", "L_Foot", (.12, .03, .15))]
ARM = [("L_Clavicle", "chest", (.1, 1.55, 0)), ("L_UpperArm", "L_Clavicle", (.3, 1.55, 0)),
       ("L_ForeArm", "L_UpperArm", (.55, 1.5, 0)), ("L_Wrist", "L_ForeArm", (.8, 1.45, 0)),
       ("L_finger_A_A", "L_Wrist", (.9, 1.45, 0))]
BODY = [("root", None, (0, 0, 0)), ("cog", "root", (0, 1.0, 0)), ("pelvis", "cog", (0, 1.0, 0)),
        ("spine_01", "pelvis", (0, 1.15, 0)), ("spine_02", "spine_01", (0, 1.35, 0)), ("chest", "spine_02", (0, 1.5, 0)),
        ("neck", "chest", (0, 1.62, 0)), ("head", "neck", (0, 1.72, 0)), ("jaw", "head", (0, 1.75, .05)),
        ("L_eyeball", "head", (.03, 1.8, .08)), ("L_brow", "head", (.03, 1.85, .08)),
        ("L_eyeblink_top", "head", (.03, 1.82, .08)), ("L_eyeblink_top_end", "L_eyeblink_top", (.03, 1.83, .09))]
BIPED_SPEC = BODY + LEG + mirror(LEG) + ARM + mirror(ARM)
BIPED = make_rig(BIPED_SPEC)
# a winged, tailed layout with other naming: wings off the chest, a tail hanging behind the pelvis
WING = [("L_WingClav", "chest", (.1, 1.6, -.05)), ("L_Wing_Upper", "L_WingClav", (.4, 1.8, -.1)),
        ("L_Wing_Wrist", "L_Wing_Upper", (.9, 2.2, -.1))]
TAIL = [("back_cloth_BASE", "pelvis", (0, 1.0, -.1)), ("DemonBackCloth_back_cloth0", "back_cloth_BASE", (0, .8, -.3)),
        ("DemonBackCloth_back_cloth1", "DemonBackCloth_back_cloth0", (0, .5, -.6)),
        ("DemonBackCloth_back_cloth2", "DemonBackCloth_back_cloth1", (0, .2, -.9))]
WINGED = make_rig(BODY + LEG + mirror(LEG) + ARM + mirror(ARM) + WING + mirror(WING) + TAIL)


def capsule(a, b, r, m=24):
    a, b = np.array(a, float), np.array(b, float)
    d = b - a
    L = np.linalg.norm(d)
    d /= L
    t = np.cross(d, [1, 0, 0] if abs(d[0]) < .9 else [0, 1, 0])
    t /= np.linalg.norm(t)
    u = np.cross(d, t)
    rings = [(a + d * r * np.sin(p), r * np.cos(p)) for p in np.linspace(-np.pi / 2, 0, 8)[:-1]]
    rings += [(a + d * s, r) for s in np.linspace(0, L, max(2, int(L / (r * .35))))]
    rings += [(b + d * r * np.sin(p), r * np.cos(p)) for p in np.linspace(0, np.pi / 2, 8)[1:]]
    return np.array([c + rr * (np.cos(q) * t + np.sin(q) * u) for c, rr in rings
                     for q in np.linspace(0, 2 * np.pi, m, endpoint=False)])


BEAK = capsule((0, -.08, 1.6), (0, -.4, 1.55), .05)   # juts forward from low on the face, below the neck cut


def skin(V, c, lm, j):
    """Each vertex to its nearest weighted bone head; the jaw and tongue only in their region, as rig_bl.py leaves them."""
    head, mouth = rigfit.mouth_region(V, lm, "axial_C"), rigfit.mouth_bones(c, lm)
    wb = rigfit.weighted_bones(c, lm)
    return [min((n for n in wb if h or n not in mouth), key=lambda n: np.linalg.norm(np.array(j[n]["head"]) - p))
            for p, h in zip(V, head)]


# Blender space (z up, facing -y), taller than the fixture rig, with a left arm only
MESH = np.concatenate([capsule(*p) for p in [
    ((0, 0, 1.0), (0, 0, 1.45), .2), ((0, 0, 1.55), (0, -.02, 1.75), .11), ((0, 0, 1.78), (0, -.03, 1.9), .09),
    ((.12, 0, 1.0), (.13, 0, .12), .09), ((-.12, 0, 1.0), (-.13, 0, .12), .09),
    ((.12, -.05, .06), (.13, -.2, .06), .06), ((-.12, -.05, .06), (-.13, -.2, .06), .06),
    ((.25, 0, 1.45), (.5, 0, 1.0), .06), ((.5, 0, 1.0), (.6, -.15, .7), .05)]])


class Classify(unittest.TestCase):
    def test_biped(self):
        c = rigfit.classify(BIPED)
        self.assertEqual({ch["id"] for ch in c["chains"]}, {"axial_C", "arm_L", "arm_R", "leg_L", "leg_R"})
        b = c["bones"]
        self.assertEqual(b["L_finger_A_A"]["chain"], "arm_L")        # no name of its own: the parent's role
        self.assertEqual(b["R_Toe_END"]["chain"], "leg_R")
        self.assertEqual((b["jaw"]["role"], b["jaw"]["follows"], b["jaw"]["weighted"]), ("extra", "axial_C", True))
        self.assertFalse(b["L_brow"]["weighted"])
        for n in ("L_eyeblink_top", "L_eyeblink_top_end"):   # unknown leaves under the head are extras, not trunk
            self.assertEqual((b[n]["role"], b[n]["chain"], b[n]["follows"], b[n]["weighted"]), ("extra", None, "axial_C", False))
        self.assertEqual(len(next(ch for ch in c["chains"] if ch["id"] == "axial_C")["bones"]), 7)
        self.assertEqual(b["root"]["role"], "none")
        self.assertEqual(next(ch for ch in c["chains"] if ch["id"] == "arm_L")["root"], "L_Clavicle")

    def test_ignore_second_rig(self):
        spirit = [("Spirit_" + n, p and "Spirit_" + p, xyz) for n, p, xyz in BIPED_SPEC if n != "root"]
        spirit = [(n, p if p != "Spirit_root" else "root", xyz) for n, p, xyz in spirit]
        rig = make_rig(BIPED_SPEC + spirit)
        self.assertIn("axial_C_1", {ch["id"] for ch in rigfit.classify(rig)["chains"]})   # two of each without it
        rig["ignore"] = ["Spirit"]
        c = rigfit.classify(rig)
        self.assertEqual({ch["id"] for ch in c["chains"]}, {"axial_C", "arm_L", "arm_R", "leg_L", "leg_R"})
        self.assertEqual((c["bones"]["Spirit_L_Calf"]["chain"], c["bones"]["Spirit_L_Calf"]["weighted"]), (None, False))

    def test_winged_tailed(self):
        c = rigfit.classify(WINGED)
        self.assertEqual({ch["id"] for ch in c["chains"]},
                         {"axial_C", "arm_L", "arm_R", "leg_L", "leg_R", "wing_L", "wing_R", "tail_C"})
        tail = next(ch for ch in c["chains"] if ch["id"] == "tail_C")
        self.assertEqual(tail["root"], "back_cloth_BASE")                # no bone named tail: the central chain behind
        self.assertEqual(len(tail["bones"]), 4)
        self.assertEqual(c["bones"]["L_Wing_Wrist"]["chain"], "wing_L")

    def test_lateral_hips_root_their_legs(self):
        # hips beside the pelvis, straight under the root: each is its leg's root, the spine stays one axial_C
        hips = [("hip_L_JNT", "root", (.12, 1.0, 0)), ("hip_R_JNT", "root", (-.12, 1.0, 0))]
        legs = [(n, "hip_L_JNT" if p == "pelvis" else p, xyz) for n, p, xyz in LEG]
        rig = make_rig(BODY + hips + legs + mirror(legs) + ARM + mirror(ARM))
        c = rigfit.classify(rig)
        self.assertEqual({ch["id"] for ch in c["chains"]}, {"axial_C", "arm_L", "arm_R", "leg_L", "leg_R"})
        self.assertEqual(next(ch for ch in c["chains"] if ch["id"] == "leg_R")["root"], "hip_R_JNT")
        self.assertEqual(c["bones"]["pelvis"]["chain"], "axial_C")
        rigfit.measure_landmarks(MESH, rig, c)   # _global_map finds axial_C

    def test_ignore_leaves_jaw_unweighted(self):
        rig = dict(BIPED, ignore=["jaw"])
        b = rigfit.classify(rig)["bones"]["jaw"]
        self.assertEqual((b["chain"], b["weighted"]), (None, False))

    def test_not_a_body(self):
        with self.assertRaises(ValueError):
            rigfit.classify(make_rig([("root", None, (0, 0, 0)), ("tail_a", "root", (0, 0, -1))]))


class Landmarks(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.c = rigfit.classify(BIPED)
        cls.lm = rigfit.measure_landmarks(MESH, BIPED, cls.c)

    def test_global_map_skips_props(self):
        staff = capsule((.7, -.2, 0.0), (.7, -.2, 2.6), .03)   # a held staff taller than the figure
        V = np.concatenate([MESH, staff])
        box = [[.6, -.3, -.1], [.8, -.1, 2.7]]
        plain = rigfit._global_map(BIPED, self.c, MESH)
        self.assertNotAlmostEqual(rigfit._global_map(BIPED, self.c, V)["scale"], plain["scale"], places=2)
        self.assertAlmostEqual(rigfit._global_map(BIPED, self.c, V, [{"chain": "arm_R", "box": box}])["scale"],
                               plain["scale"], places=6)

    def test_present_and_missing(self):
        ch = self.lm["chains"]
        self.assertEqual({k: v["present"] for k, v in ch.items()},
                         {"axial_C": True, "arm_L": True, "arm_R": False, "leg_L": True, "leg_R": True})

    def test_tips_on_the_mesh(self):
        ch = self.lm["chains"]
        self.assertAlmostEqual(ch["axial_C"]["tip"][2], 1.99, delta=0.1)           # top of the head
        self.assertLess(ch["leg_L"]["tip"][2], 0.15)                               # the floor
        self.assertGreater(ch["leg_L"]["tip"][0], 0)                               # on the left side of the mesh
        self.assertLess(ch["leg_R"]["tip"][0], 0)
        self.assertGreater(ch["arm_L"]["tip"][0], 0.4)                             # the hand, out to the left
        self.assertLess(ch["arm_L"]["tip"][2], 1.0)
        self.assertAlmostEqual(self.lm["center_x"], 0.0, delta=0.03)               # the missing arm does not shift it

    def test_fit(self):
        j = rigfit.fit_joints(BIPED, self.c, self.lm, MESH)
        self.assertEqual(set(j), {b["name"] for b in BIPED["bones"]})
        lo, hi = MESH.min(axis=0), MESH.max(axis=0)
        for n in rigfit.weighted_bones(self.c, self.lm):
            h = np.array(j[n]["head"])
            self.assertTrue(((h >= lo - 1e-6) & (h <= hi + 1e-6)).all(), n)
        self.assertNotIn("R_UpperArm", rigfit.weighted_bones(self.c, self.lm))     # absent: at rest, no weight
        self.assertIn("jaw", rigfit.weighted_bones(self.c, self.lm))
        self.assertLess(j["L_Wrist"]["head"][2], j["L_UpperArm"]["head"][2])       # the arm hangs the way the mesh's does


class Gate(unittest.TestCase):
    def test_gate(self):
        c = rigfit.classify(BIPED)
        lm = rigfit.measure_landmarks(MESH, BIPED, c)
        j = rigfit.fit_joints(BIPED, c, lm, MESH)
        dom = skin(MESH, c, lm, j)
        g = rigfit.weight_gate(MESH, dom, c, lm, j)
        self.assertEqual(g["unweighted"], 0)
        self.assertTrue(g["pass"], g)
        self.assertFalse(rigfit.weight_gate(MESH, [None] + dom[1:], c, lm, j)["pass"])
        none = {**lm, "chains": {i: {**e, "present": False} for i, e in lm["chains"].items()}}
        g = rigfit.weight_gate(MESH, [None] * len(MESH), c, none, j)   # no chain found: a clear failure, no crash
        self.assertFalse(g["pass"])
        self.assertEqual(g["unweighted"], len(MESH))
        self.assertIn("no donor chain", g["error"])

    def test_measured_drop_fails(self):
        # a chain the fit dropped because another limb took its part (not one the spec lists as absent) fails the gate
        c = rigfit.classify(BIPED)
        lm = rigfit.measure_landmarks(MESH, BIPED, c)
        j = rigfit.fit_joints(BIPED, c, lm, MESH)
        dom = skin(MESH, c, lm, j)
        self.assertTrue(rigfit.weight_gate(MESH, dom, c, lm, j)["pass"])
        arm = {**lm["chains"]["arm_R"], "reason": "it ends on arm_L, which has more of the mesh", "dropped": True}
        g = rigfit.weight_gate(MESH, dom, c, {**lm, "chains": {**lm["chains"], "arm_R": arm}}, j)
        self.assertFalse(g["pass"])
        self.assertIn("arm_R dropped: it ends on arm_L", g["error"])
        self.assertIn("add `absent: arm` to the brief", g["error"])
        self.assertNotIn("  ", g["error"])                       # one sentence, no runs of spaces

    def test_snap_only_weighted_capped_and_reported(self):
        c = rigfit.classify(WINGED)
        lm = rigfit.measure_landmarks(MESH, WINGED, c)
        calls = []
        def snap(p):
            calls.append(p)
            return p + np.array([0, 0, 0.5])   # every snapped joint "moves" 0.5
        moves = {}
        rigfit.fit_joints(WINGED, c, lm, MESH, snap, moves)
        wb = set(rigfit.weighted_bones(c, lm))
        self.assertEqual(set(moves), wb)           # cloth and chain extras are left where the fit put them
        self.assertEqual(len(calls), len(wb))
        self.assertTrue(all(abs(m - 0.5 / lm["height"]) < 1e-9 for m in moves.values()))
        j = rigfit.fit_joints(WINGED, c, lm, MESH)
        dom = ["cog"] * len(MESH)
        g = rigfit.weight_gate(MESH, dom, c, lm, j, moves)
        self.assertIn("cog", g["snaps_over_cap"])  # a big move fails the gate and is listed
        self.assertFalse(g["pass"])
        small = {n: 0.01 for n in wb}
        self.assertEqual(rigfit.weight_gate(MESH, dom, c, lm, j, small)["snaps_over_cap"], {})


class Trunk(unittest.TestCase):
    def test_unnamed_bone_between_trunk_bones_is_trunk(self):
        # a many-legged layout: cog -> thorax (no trunk word) -> head, the legs hang off the thorax
        spec = [("root", None, (0, 0, 0)), ("cog", "root", (0, 1.0, 0)), ("thorax", "cog", (0, 1.0, .1)),
                ("head", "thorax", (0, 1.1, .6)), ("L_eyelid", "head", (.05, 1.2, .7))]
        spec += [(n.replace("L_", "L_%s_" % k), p if p == "pelvis" else p.replace("L_", "L_%s_" % k), (x, y, z + dz))
                 for k, dz in (("front", .3), ("rear", -.3)) for n, p, (x, y, z) in LEG]
        spec = [(n, "thorax" if p == "pelvis" else p, xyz) for n, p, xyz in spec]
        spec += mirror(spec[5:])
        c = rigfit.classify(make_rig(spec))
        axial = [ch for ch in c["chains"] if ch["role"] == "axial"]
        self.assertEqual([ch["id"] for ch in axial], ["axial_C"])        # one trunk, not split at the thorax
        self.assertEqual(c["bones"]["thorax"]["chain"], "axial_C")
        self.assertEqual(c["bones"]["L_eyelid"]["role"], "extra")         # an unknown leaf stays an extra

    def test_jaw_hinge_when_the_trunk_lies_forward(self):
        V = np.concatenate([capsule((0, 1, 1), (0, -1, 1), .3), capsule((0, -1.2, .9), (0, -1.5, .9), .1)])
        lm = {"center_x": 0.0, "chains": {"axial_C": {"root": [0, 1, 1], "tip": [0, -1.5, 1]}}}
        h = rigfit.mouth_hinge(V, lm, "axial_C")
        self.assertTrue(np.all(np.isfinite(h)))
        self.assertAlmostEqual(h[0], 0.0, delta=0.01)
        self.assertLess(h[1], -1.0)                       # in the snout, ahead of the head
        self.assertLess(abs(h[2] - .95), .15)             # at the snout's height


LEGS_ONLY = BODY + LEG + mirror(LEG)
TRUNK_LEGS = [capsule(*p) for p in [
    ((0, 0, 1.0), (0, 0, 1.45), .2), ((0, 0, 1.55), (0, -.02, 1.75), .11), ((0, 0, 1.78), (0, -.03, 1.9), .09),
    ((-.12, 0, 1.0), (-.13, 0, .12), .09), ((-.12, -.05, .06), (-.13, -.2, .06), .06)]]   # body and right leg


class BodyParts(unittest.TestCase):
    def test_limb_on_another_part_is_dropped_with_a_reason(self):
        # the donor's left arm reaches forward (a palp); the mesh's only mass on that side runs backward off the chest
        palp = [("L_UpperArm", "chest", (.15, 1.45, .05)), ("L_ForeArm", "L_UpperArm", (.2, 1.45, .4)),
                ("L_Wrist", "L_ForeArm", (.2, 1.45, .7))]
        rig = make_rig(LEGS_ONLY + palp + mirror(palp))
        V = np.concatenate([MESH, capsule((.2, .1, 1.4), (.2, .8, 1.4), .06)])
        c = rigfit.classify(rig)
        lm = rigfit.measure_landmarks(V, rig, c)
        self.assertFalse(lm["chains"]["arm_L"]["present"])
        self.assertIn("degrees", lm["chains"]["arm_L"]["reason"])
        self.assertTrue(lm["chains"]["leg_L"]["present"])
        j = rigfit.fit_joints(rig, c, lm, V)
        dom = [min(rigfit.weighted_bones(c, lm), key=lambda n: np.linalg.norm(np.array(j[n]["head"]) - p)) for p in V]
        g = rigfit.weight_gate(V, dom, c, lm, j)
        self.assertIn("arm_L", g["absent"])
        self.assertFalse(g["pass"])                                 # a part another limb took fails until confirmed
        self.assertIn("absent: arm", g["error"])
        lm = rigfit.measure_landmarks(V, rig, c, ("arm",))          # the spec says there is no arm: it passes
        j = rigfit.fit_joints(rig, c, lm, V)
        part, wb = rigfit.regions(V, c, lm, j), rigfit.weighted_bones(c, lm)
        dom = [min((n for n in wb if c["bones"][n]["chain"] == k), key=lambda n: np.linalg.norm(np.array(j[n]["head"]) - p))
               for p, k in zip(V, part)]   # each vertex skinned to its own part, as rig_bl.py leaves it
        dom = [s if s == "jaw" else d for s, d in zip(skin(V, c, lm, j), dom)]   # the jaw keeps its mouth
        self.assertTrue(rigfit.weight_gate(V, dom, c, lm, j)["pass"])

    def test_shell_skinned_to_a_leg_fails(self):
        # a broad mass behind the left hip: nearer the thigh bone than the spine, but outside the leg: the trunk's
        rig = make_rig(LEGS_ONLY)
        shell = capsule((-.15, .45, .85), (.15, .45, .85), .2, 96)
        V = np.concatenate(TRUNK_LEGS + [capsule((.12, 0, 1.0), (.13, 0, .12), .09),
                                         capsule((.12, -.05, .06), (.13, -.2, .06), .06), shell])
        c = rigfit.classify(rig)
        lm = rigfit.measure_landmarks(V, rig, c)
        j = rigfit.fit_joints(rig, c, lm, V)
        n = len(V) - len(shell)
        self.assertGreater((rigfit.regions(V, c, lm, j)[n:] == "axial_C").mean(), 0.9)
        dom = skin(V, c, lm, j)[:n]
        self.assertFalse(rigfit.weight_gate(V, dom + ["L_Thigh"] * len(shell), c, lm, j)["pass"])
        self.assertTrue(rigfit.weight_gate(V, dom + ["pelvis"] * len(shell), c, lm, j)["pass"])

    def test_a_few_stray_vertices_do_not_move_a_tip(self):
        # a T-pose donor arm on a hanging mesh arm with a horn above the shoulder: the horn's 5 vertices are all the
        # arm owns at first; it must not pull the tip up there, the arm is found later
        arms = [((.3, 0, 1.3), (.45, 0, .9), .05), ((.45, 0, .9), (.5, -.1, .6), .045)]
        arms += [((-x, y, z), (-x2, y2, z2), r) for (x, y, z), (x2, y2, z2), r in arms]
        horn = np.array((.5, 0, 1.75)) + np.random.RandomState(0).normal(0, .003, (5, 3))
        V = np.concatenate(TRUNK_LEGS[:3] + [capsule(*p) for p in arms] + [
            capsule((.12, 0, 1.0), (.13, 0, .12), .09), capsule((-.12, 0, 1.0), (-.13, 0, .12), .09),
            capsule((.12, -.05, .06), (.13, -.2, .06), .06), capsule((-.12, -.05, .06), (-.13, -.2, .06), .06),
            horn, horn * [-1, 1, 1]])
        lm = rigfit.measure_landmarks(V, BIPED, rigfit.classify(BIPED))
        self.assertTrue(lm["chains"]["arm_L"]["present"])
        self.assertLess(lm["chains"]["arm_L"]["tip"][2], 0.8)     # the hand, not the horn

    def test_limb_root_stays_at_the_donors_root(self):
        # a hand-like mass by the left hip: the leg roots stay at the hips instead of drifting round by round
        LO = make_rig(LEGS_ONLY)
        V = np.concatenate(TRUNK_LEGS + [capsule((.12, 0, 1.0), (.13, 0, .12), .09),
                                         capsule((.12, -.05, .06), (.13, -.2, .06), .06),
                                         capsule((.3, 0, .95), (.4, 0, .75), .06)])
        lm = rigfit.measure_landmarks(V, LO, rigfit.classify(LO))
        for leg in ("leg_L", "leg_R"):
            self.assertLess(abs(lm["chains"][leg]["root"][2] - 1.0), 0.1, leg)
        self.assertLess(lm["chains"]["leg_L"]["root"][0], 0.28)

    def test_central_tip_on_the_symmetry_plane(self):
        # the head leans off the plane; the trunk's tip stays on it
        V = np.concatenate(TRUNK_LEGS[:2] + [capsule((.05, 0, 1.78), (.06, -.03, 1.9), .09),
                                             capsule((.12, 0, 1.0), (.13, 0, .12), .09),
                                             capsule((-.12, 0, 1.0), (-.13, 0, .12), .09),
                                             capsule((.12, -.05, .06), (.13, -.2, .06), .06),
                                             capsule((-.12, -.05, .06), (-.13, -.2, .06), .06)])
        lm = rigfit.measure_landmarks(V, BIPED, rigfit.classify(BIPED))
        self.assertAlmostEqual(lm["chains"]["axial_C"]["tip"][0], lm["center_x"], delta=1e-9)

    def test_central_joints_on_the_symmetry_plane(self):
        # the neck and head lean off the plane and one arm is raised: every trunk joint stays on the plane
        V = np.concatenate(TRUNK_LEGS[:1] + [capsule((.04, 0, 1.55), (.06, -.02, 1.75), .11),
                                             capsule((.07, 0, 1.78), (.08, -.03, 1.9), .09),
                                             capsule((.25, 0, 1.45), (.5, 0, 1.8), .06),
                                             capsule((.12, 0, 1.0), (.13, 0, .12), .09),
                                             capsule((-.12, 0, 1.0), (-.13, 0, .12), .09),
                                             capsule((.12, -.05, .06), (.13, -.2, .06), .06),
                                             capsule((-.12, -.05, .06), (-.13, -.2, .06), .06)])
        c = rigfit.classify(BIPED)
        lm = rigfit.measure_landmarks(V, BIPED, c)
        j = rigfit.fit_joints(BIPED, c, lm, V)
        for n in next(ch for ch in c["chains"] if ch["id"] == "axial_C")["bones"]:
            self.assertAlmostEqual(j[n]["head"][0], lm["center_x"], delta=1e-9, msg=n)

    def test_spec_anatomy_drops_a_role(self):
        c = rigfit.classify(WINGED)
        lm = rigfit.measure_landmarks(MESH, WINGED, c, ("wing",))
        for side in "LR":
            self.assertFalse(lm["chains"]["wing_" + side]["present"])
            self.assertIn("spec", lm["chains"]["wing_" + side]["reason"])
        self.assertNotIn("L_Wing_Upper", rigfit.weighted_bones(c, lm))

    def test_leg_tip_on_the_floor(self):
        # a long spur off the knee lies farther from the hip than the foot: the leg still ends on the floor
        V = np.concatenate(TRUNK_LEGS + [capsule((.12, 0, 1.0), (.13, 0, .12), .09), capsule((.12, -.05, .06), (.13, -.2, .06), .06),
                                         capsule((.12, -.05, .55), (.12, -1.3, .6), .05)])
        lm = rigfit.measure_landmarks(V, make_rig(LEGS_ONLY), rigfit.classify(make_rig(LEGS_ONLY)))
        self.assertLess(lm["chains"]["leg_L"]["tip"][2], 0.15)

    def test_straight_limb_takes_the_measured_axis(self):
        # the donor's knee bends far forward; the mesh's leg is straight: the knee goes onto the measured leg axis
        bent = [(n, p, (x, y, z + (.35 if n.endswith("Calf") else 0))) for n, p, (x, y, z) in LEG]
        rig = make_rig(BODY + bent + mirror(bent))
        V = np.concatenate(TRUNK_LEGS + [capsule((.12, 0, 1.0), (.13, 0, .12), .09), capsule((.12, -.05, .06), (.13, -.2, .06), .06)])
        c = rigfit.classify(rig)
        lm = rigfit.measure_landmarks(V, rig, c)
        knee = np.array(rigfit.fit_joints(rig, c, lm, V)["L_Calf"]["head"])
        self.assertLess(abs(knee[1]), 0.09)                    # inside the straight leg, not out in front of it
        self.assertAlmostEqual(lm["chains"]["axial_C"]["tip"][0], lm["center_x"], delta=1e-9)   # central tip on the plane

    def test_bent_limb_keeps_its_bend(self):
        # a spider's leg: the knee rises high out to the side, far off the hip->foot line, on the donor and the mesh
        bent = [("L_Thigh", "pelvis", (.12, 1.0, 0)), ("L_Calf", "L_Thigh", (.55, 1.3, 0)), ("L_Foot", "L_Calf", (.75, .1, 0)),
                ("L_Toe_END", "L_Foot", (.75, .03, .15))]
        rig = make_rig(BODY + bent + mirror(bent))
        legs = [((.12, 0, 1.0), (.55, 0, 1.3), .07), ((.55, 0, 1.3), (.75, 0, .12), .07), ((.75, -.05, .06), (.76, -.2, .06), .05)]
        legs += [((-a[0], a[1], a[2]), (-b[0], b[1], b[2]), r) for a, b, r in legs]
        V = np.concatenate(TRUNK_LEGS[:3] + [capsule(*p) for p in legs])
        c = rigfit.classify(rig)
        j = rigfit.fit_joints(rig, c, rigfit.measure_landmarks(V, rig, c), V)
        for n, x in (("L_Calf", .55), ("R_Calf", -.55)):
            knee = np.array(j[n]["head"])
            self.assertLess(np.linalg.norm(knee - (x, 0, 1.3)), 0.1, knee)   # at the mesh's knee, not pulled straight

    def test_high_donor_knee_stays_out_of_a_shell(self):
        # the donor's knee rises out to the side; the mesh's leg is straight under a wide shell: the knee stays on the leg
        spider = [("L_Thigh", "pelvis", (.12, 1.0, 0)), ("L_Calf", "L_Thigh", (.4, 1.3, 0)), ("L_Foot", "L_Calf", (.15, .1, 0)),
                  ("L_Toe_END", "L_Foot", (.15, .03, .15))]
        rig = make_rig(BODY + spider + mirror(spider))
        V = np.concatenate(TRUNK_LEGS + [capsule((.12, 0, 1.0), (.13, 0, .12), .09),
                                         capsule((.12, -.05, .06), (.13, -.2, .06), .06), capsule((-.5, 0, 1.3), (.5, 0, 1.3), .15)])
        c = rigfit.classify(rig)
        j = rigfit.fit_joints(rig, c, rigfit.measure_landmarks(V, rig, c), V)
        self.assertLess(j["L_Calf"]["head"][0], 0.3)           # over the leg, not out in the shell

    def test_prop_attach_point_is_not_the_trunk(self):
        # a weapon socket far in front of the chest (#532): the trunk's axis and the neck stay where they are without it
        rig = make_rig(BIPED_SPEC + [("two_hand_weapon_attach_main", "pelvis", (0, 1.4, 1.5))])
        a = rigfit.measure_landmarks(MESH, BIPED, rigfit.classify(BIPED))["chains"]["axial_C"]
        b = rigfit.measure_landmarks(MESH, rig, rigfit.classify(rig))["chains"]["axial_C"]
        self.assertAlmostEqual(a["donor_length"], b["donor_length"], places=6)
        self.assertAlmostEqual(a["neck"][1], b["neck"][1], delta=0.02)

    def test_hand_fitted_joints_and_a_prop(self):
        # refine.json `joints` places a chain as given; `props` gives a box of vertices to that chain's hand
        c = rigfit.classify(BIPED)
        arm = [[-.25, 0, 1.5], [-.45, 0, 1.1], [-.6, -.05, .8]]
        box = [[-.7, -.2, 0], [-.5, .2, .75]]
        V = np.concatenate([MESH, capsule((-.6, -.05, .75), (-.6, -.05, .05), .03)])
        lm = rigfit.measure_landmarks(V, BIPED, c, joints={"arm_R": arm}, props=[{"chain": "arm_R", "box": box}])
        e = lm["chains"]["arm_R"]
        self.assertTrue(e["present"])
        self.assertEqual((e["root"], e["tip"]), (arm[0], arm[-1]))
        j = rigfit.fit_joints(BIPED, c, lm, V)
        self.assertLess(np.linalg.norm(np.array(j["R_Wrist"]["head"]) - arm[-1]), 0.12)
        part = rigfit.regions(V, c, lm, j)
        self.assertTrue((part[len(MESH):][V[len(MESH):, 2] < .7] == "arm_R").all())
        (_, end), = rigfit.prop_bones(c, lm, j)
        self.assertEqual(c["bones"][end]["chain"], "arm_R")
        with self.assertRaises(ValueError):
            rigfit.measure_landmarks(V, BIPED, c, joints={"arm_X": arm})
        with self.assertRaises(ValueError):
            rigfit.measure_landmarks(V, BIPED, c, props=[{"chain": "arm_X", "box": box}])
        moves = {}   # a snap never moves a hand-fitted joint
        js = rigfit.fit_joints(BIPED, c, lm, V, snap=lambda p: np.asarray(p) + 1.0, moves=moves)
        self.assertEqual(js["R_Wrist"]["head"], j["R_Wrist"]["head"])
        self.assertNotIn("R_Wrist", moves)

    def test_mouth_hinge_without_a_head_is_a_clear_error(self):
        lm = {"center_x": 0.0, "chains": {"axial_C": {"root": [0, 0, 0], "tip": [0, 0, 5.0]}}}
        with self.assertRaisesRegex(ValueError, "no mesh beyond the neck"):
            rigfit.mouth_hinge(capsule((0, 0, 0), (0, 0, 1), .2), lm, "axial_C")


class Mouth(unittest.TestCase):
    def test_jaw_hinge_at_the_snout(self):
        c = rigfit.classify(BIPED)
        # a head with a snout: the mesh grows forward (-y) at mouth height
        snout = capsule((0, -0.05, 1.7), (0, -0.45, 1.7), 0.08)
        V = np.concatenate([MESH, snout])
        lm = rigfit.measure_landmarks(V, BIPED, c)
        hinge = rigfit.mouth_hinge(V, lm, "axial_C")
        j = rigfit.fit_joints(BIPED, c, lm, V)
        self.assertLess(hinge[1], -0.05)                      # forward of the head's middle
        self.assertAlmostEqual(hinge[0], lm["center_x"], delta=0.01)
        self.assertTrue(np.allclose(j["jaw"]["head"], hinge))  # the jaw bone is at the landmark

    def test_beak_below_the_neck_is_head(self):
        # a beak juts forward from low on the face, below the neck cut: it is head, and the mouth is on it
        c = rigfit.classify(BIPED)
        V = np.concatenate([MESH, BEAK])
        lm = rigfit.measure_landmarks(V, BIPED, c)
        self.assertGreater(rigfit.head_mask(V, lm, "axial_C")[len(MESH):].mean(), 0.8)
        self.assertLess(rigfit.mouth_hinge(V, lm, "axial_C")[1], -0.15)             # out on the beak
        self.assertFalse(rigfit.head_mask(MESH, rigfit.measure_landmarks(MESH, BIPED, c), "axial_C")[MESH[:, 2] < 1.5].any())

    def test_jaw_reaches_the_front_of_the_face(self):
        c = rigfit.classify(BIPED)
        V = np.concatenate([MESH, BEAK])
        lm = rigfit.measure_landmarks(V, BIPED, c)
        j = rigfit.fit_joints(BIPED, c, lm, V)
        dom = skin(V, c, lm, j)
        g = rigfit.weight_gate(V, dom, c, lm, j)
        self.assertTrue(g["pass"], g)
        self.assertGreater(g["mouth_front"]["axial_C"], 0)
        g = rigfit.weight_gate(V, ["head" if d == "jaw" and p[1] < -0.2 else d for p, d in zip(V, dom)], c, lm, j)
        self.assertFalse(g["pass"])                                    # a jaw that stops short of the beak's front fails
        self.assertEqual(g["mouth_front"]["axial_C"], 0)
        self.assertIn("front of the face", g["error"])

    def test_bones_under_the_jaw_move_with_it(self):
        # a mandible under the jaw (no jaw word of its own) goes to the mouth with it, so the jaw keeps its own length
        rig = make_rig(BODY + [("L_lower_mandible", "jaw", (.02, 1.74, .1))] + LEG + mirror(LEG))
        c = rigfit.classify(rig)
        V = np.concatenate([MESH, capsule((0, -0.05, 1.7), (0, -0.45, 1.7), 0.08)])
        lm = rigfit.measure_landmarks(V, rig, c)
        j = rigfit.fit_joints(rig, c, lm, V)
        donor = lm["global"]["scale"] * np.linalg.norm([.02, -.01, .05])   # the donor's jaw -> mandible, scaled
        self.assertLess(np.linalg.norm(np.array(j["jaw"]["tail"]) - j["jaw"]["head"]), 2 * donor)

    def test_jaw_weights_only_the_head(self):
        c = rigfit.classify(BIPED)
        V = np.concatenate([MESH, capsule((0, -0.05, 1.7), (0, -0.45, 1.7), 0.08)])
        lm = rigfit.measure_landmarks(V, BIPED, c)
        j = rigfit.fit_joints(BIPED, c, lm, V)
        dom = skin(V, c, lm, j)
        g = rigfit.weight_gate(V, dom, c, lm, j)
        self.assertTrue(g["pass"], g)
        self.assertGreater(g["mouth"]["jaw"]["vertices"], 0)
        self.assertEqual(g["mouth"]["jaw"]["outside"], 0)
        chest = [i for i, p in enumerate(V) if abs(p[2] - 1.3) < 0.05 and dom[i] in ("spine_02", "chest")]
        g = rigfit.weight_gate(V, ["jaw" if i in chest else d for i, d in enumerate(dom)], c, lm, j)
        self.assertFalse(g["pass"])                                    # a jaw reaching down into the chest fails
        self.assertEqual(g["mouth"]["jaw"]["outside"], len(chest))
        self.assertIn("jaw weights %d vertices outside the head below the jaw hinge" % len(chest), g["error"])
        top = [i for i, p in enumerate(V) if p[2] > 1.9 and dom[i] == "head"]
        g = rigfit.weight_gate(V, ["jaw" if i in top else d for i, d in enumerate(dom)], c, lm, j)
        self.assertEqual(g["mouth"]["jaw"]["outside"], len(top))       # nor up into the skull above its hinge
        self.assertFalse(g["pass"])


if __name__ == "__main__":
    unittest.main()
