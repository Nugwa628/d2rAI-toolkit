"""The authored-monster route (assetkit.monster3d.author): timing, skeleton rewrite, quantising and the classic files."""
import types
import ast
import json
import re
import tempfile
import unittest
from pathlib import Path
from unittest import mock

try:
    import numpy, PIL  # noqa: E401,F401  (assetkit's own dependencies: pip install -r assetkit/requirements.txt)
except ImportError as _e:
    raise unittest.SkipTest("assetkit needs numpy and Pillow (assetkit/requirements.txt): %s" % _e)

import numpy as np
from PIL import Image

from assetkit.formats import d2r_model as dm, dcc
from assetkit.monster3d import author, common, run
from assetkit.view import classic

BL = Path(__file__).resolve().parents[1] / "assetkit" / "monster3d" / "blender" / "author_bl.py"


def rot_z(deg):
    c, s = np.cos(np.radians(deg)), np.sin(np.radians(deg))
    return np.array([[c, -s, 0, 0], [s, c, 0, 0], [0, 0, 1, 0], [0, 0, 0, 1]], float)


def trans(x, y, z):
    M = np.eye(4)
    M[:3, 3] = (x, y, z)
    return M


def bone(name, parent, world):
    return {"Name": name, "ParentIndex": parent, "InverseWorldTransform": [float(x) for x in np.linalg.inv(world).T.ravel()],
            "Transform": dm.Transform(7, (0, 0, 0), (0, 0, 0, 1), (1, 0, 0, 0, 1, 0, 0, 0, 1))}


class AuthorTest(unittest.TestCase):
    def test_hd_states_are_bound_to_the_monsters_weapon_class(self):
        sm = {"states": [{"modeId": 1, "_name": "Idle", "animationBindings": {"1hs": ["idle_a"]}},
                         {"modeId": 100, "_name": "Walk", "animationBindings": {"1hs": ["walk_a", "walk_b"]}},
                         {"modeId": 4, "_name": "Hit", "animationBindings": {"1hs": ["hit_a"]}}]}
        modes = {"NU": {"clip": "idle"}, "WL": {"clip": "walk"}}
        author.bind_states(sm, "hth", modes, {"idle_a": "idle", "walk_a": "walk"})
        for st in sm["states"]:
            self.assertIn("hth", st["animationBindings"])
        by = {st["_name"]: st["animationBindings"] for st in sm["states"]}
        self.assertEqual(by["Idle"], {"1hs": ["idle_a"], "hth": ["idle_a"]})
        self.assertEqual(by["Walk"], {"1hs": ["walk_a"], "hth": ["walk_a"]})
        self.assertEqual(by["Hit"], {"1hs": ["hit_a"], "hth": ["hit_a"]})

    def test_skills_take_the_donors_sequence_states(self):
        # #570: the donor's machine had no state for Lucion's dash, so he glided through it
        sq = lambda i, k: {"stateId": i, "modeId": 14, "skillIndex": k, "stepIndex": 0, "_name": "d%d" % i,  # noqa: E731
                           "loopCount": 1, "animationBindings": {}}
        sm = {"states": [sq(15, 194), sq(16, 195), sq(20, 199), sq(21, 198)]}
        skills = {"644": {"name": "Skill_LucionDash", "clips": ["dash"], "state": 20, "loop": True},
                  "186": {"name": "Skill_PrimeBolt", "clips": ["cast", "attack2"]}}
        author.bind_states(sm, "hth", {}, {"skill5": "dash"}, skills)
        by = {st["stateId"]: st for st in sm["states"]}
        self.assertEqual((by[20]["skillIndex"], by[20]["loopCount"], by[20]["animationBindings"]), (644, 0, {"hth": ["skill5"]}))
        self.assertEqual((by[15]["skillIndex"], by[15]["_name"], by[15]["animationBindings"]),
                         (186, "Skill_PrimeBolt", {"hth": ["cast", "attack2"]}))
        with self.assertRaises(SystemExit):
            author.bind_states(sm, "hth", {}, {}, {str(k): {"clips": ["x"]} for k in range(10)})

    def test_projected_skills_fall_back_to_available_donor_states(self):
        def state(state_id, skill, clip):
            return {"stateId": state_id, "modeId": 14, "skillIndex": skill, "stepIndex": 0,
                    "_name": clip, "loopCount": 1, "animationBindings": {"hth": [clip]}}

        with tempfile.TemporaryDirectory() as tmp:
            unit = Path(tmp)
            project = {"states": [state(70, 42, "dash"), state(71, 43, "cast"), state(15, 44, "strike")]}
            (unit / "unit_state_machine.json").write_text(json.dumps(project), encoding="utf-8")
            variant = {"states": [state(15, 45, "slam")]}
            (unit / "variant_state_machine.json").write_text(json.dumps(variant), encoding="utf-8")
            skills = run.project_skills(unit, "hth")

        donor = {"states": [state(15, 90, "donor1"), state(16, 42, "donor2"),
                            state(20, 44, "donor3"), state(21, 45, "donor4")]}
        author.bind_states(donor, "hth", {}, {"host_dash": "dash"}, skills)
        self.assertEqual([(st["stateId"], st["skillIndex"], st["animationBindings"]["hth"]) for st in donor["states"]],
                         [(15, 44, ["strike"]), (16, 42, ["host_dash"]), (20, 43, ["cast"]), (21, 45, ["slam"])])

    def test_split_secondary_cuts_a_tail_from_the_leg_it_grew_into(self):
        # #570: Lucion's side tail fused into his leg; bone 0 tail, 1 knee, 2 spine
        I = np.array([[0, 1, 2, 0]] * 4)
        W = np.array([[0.7, 0.3, 0, 0], [0.8, 0.2, 0, 0], [0.2, 0.8, 0, 0], [0, 0, 1.0, 0]])
        lod = {"pos": np.arange(12.0).reshape(4, 3), "nrm": np.zeros((4, 3)), "uv": np.zeros((4, 2)),
               "tris": np.array([[0, 1, 2], [2, 3, 0]]), "bone_idx": I, "weights": W}
        new, n_cut, n_iso = author.split_secondary(lod, {0}, {1})
        self.assertEqual(n_iso, 3)
        np.testing.assert_allclose(new["weights"][:3, :2], [[1, 0], [1, 0], [0, 1]])
        # tri 0 is tail (2 of 3): vertex 2 (knee) is copied for it with tail weights; tri 1 is the leg's: 0 copied
        self.assertEqual(n_cut, 2)
        self.assertEqual(len(new["pos"]), 6)
        t0, t1 = new["tris"]
        self.assertEqual(list(t0[:2]), [0, 1])
        self.assertEqual(new["weights"][t0[2]][0], 1.0)
        np.testing.assert_allclose(new["pos"][t0[2]], lod["pos"][2])
        self.assertEqual(new["weights"][t1[2]][1], 1.0)
        self.assertEqual(list(t1[:2]), [2, 3])

    def test_absorb_islands_returns_a_leg_patch_to_the_leg(self):
        # #570: a few knee vertices just over half on a side tail, ringed by leg, were cut off with the tail
        ring = [(np.cos(a), np.sin(a), 0.0) for a in np.linspace(0, 2 * np.pi, 7)[:-1]]
        pos = np.array([(0.0, 0.0, 0.0)] + ring)
        T = np.array([[0, 1 + i, 1 + (i + 1) % 6] for i in range(6)])
        sl = np.array([0.4] + [1.0] * 6)
        so = 1.0 - sl
        side = (so > sl).astype(int)
        self.assertEqual(list(author.absorb_islands(pos, T, side, so, sl)), [0] * 7)
        so[0], sl[0] = 1.0, 0.0                       # wholly on the tail: a real tail tip, kept
        self.assertEqual(author.absorb_islands(pos, T, side, so, sl)[0], 1)

    def test_add_bones_brings_skinned_bones_and_their_ancestors(self):
        O = lambda n, p: dm.Obj(None, {"Name": n, "ParentIndex": p})  # noqa: E731
        full = [O("root", -1), O("spine", 0), O("wing_clav", 1), O("wing_arm", 2), O("head", 1)]
        model = [O("root", -1), O("spine", 0), O("head", 1)]
        self.assertEqual(author.add_bones(model, full, ["wing_arm", "head", "nope"]), ["wing_clav", "wing_arm"])
        self.assertEqual([(b["Name"], b["ParentIndex"]) for b in model[3:]], [("wing_clav", 1), ("wing_arm", 3)])

    def test_mode_length_is_classic_timing(self):
        self.assertAlmostEqual(author.mode_length({"frames": 14, "speed": 200}), 14 / (25 * 200 / 256))
        self.assertAlmostEqual(author.mode_length({"frames": 8, "speed": 256}), 0.32)

    def test_view_keys_follow_the_render_turns(self):
        """author_bl.py turns the monster by DIR_YAW per classic direction; assetkit.view's key k is k x 45 degrees
        clockwise on screen from the bottom, which is a turn of -45 k."""
        src = BL.read_text(encoding="utf-8")
        yaw = ast.literal_eval(re.search(r"DIR_YAW = (\[[^\]]*\])", src).group(1))
        for d, y in enumerate(yaw):
            self.assertEqual(author.VIEW_KEY[d], (-y // 45) % 8)

    def test_set_bind_rewrites_moved_bones_and_their_children(self):
        root, arm, hand = np.eye(4), trans(1, 2, 0), trans(1, 2, 0) @ rot_z(30) @ trans(2, 0, 0)
        bones = [bone("root", -1, root), bone("arm", 0, arm), bone("hand", 1, hand), bone("other", 0, trans(0, 1, 0))]
        new_arm = trans(1, 3, 0)
        new_hand = new_arm @ rot_z(30) @ trans(2.5, 0, 0)
        done = author.set_bind(bones, {"root": root, "arm": new_arm, "hand": new_hand, "other": trans(0, 1, 0)})
        self.assertEqual(sorted(done), ["arm", "hand"])
        for b, W in ((bones[1], new_arm), (bones[2], new_hand)):
            got = np.linalg.inv(np.array(b["InverseWorldTransform"]).reshape(4, 4).T)
            self.assertTrue(np.allclose(got, W))
        from assetkit.view import gr2
        t = bones[2]["Transform"]
        L = gr2.compose(t.position, t.orientation, t.scale_shear)
        self.assertTrue(np.allclose(new_arm @ L, new_hand))

    def test_fit_rig_binds_are_rigid_even_when_the_donor_scales_a_bone(self):
        # #509: a donor bone bound with scale and shear (a wing membrane) made the fitted bind non-rigid
        wing = trans(1, 2, 0) @ rot_z(40)
        skew = np.eye(4)
        skew[:3, :3] = [[4.9, 0.3, 0], [0, 4.9, 0], [0, 0, 4.9]]
        donor = [{"name": "root", "parent": -1, "world": np.eye(4).tolist()},
                 {"name": "wing", "parent": 0, "world": wing.tolist()},
                 {"name": "membrane", "parent": 1, "world": (wing @ trans(2, 0, 0) @ skew).tolist()}]
        with tempfile.TemporaryDirectory() as t:
            out = Path(t) / "rig.json"
            with mock.patch.object(common, "need_monster", lambda: {"donor": "d"}), \
                    mock.patch.object(author, "prefetch", lambda d: None), \
                    mock.patch.object(author, "donor_skeleton", lambda d: donor):
                author.cmd_rig([str(out)])
            fit = json.loads(out.read_text())["bones"]
        for b, d in zip(fit, donor):
            W = np.array(b["world"])
            self.assertTrue(np.allclose(W[:3, :3].T @ W[:3, :3], np.eye(3)), b["name"])
            self.assertTrue(np.allclose(W[:3, 3], np.array(d["world"])[:3, 3]))
        self.assertTrue(np.allclose(fit[1]["world"], wing))       # a rigid bind is kept as it is
        # the fit moves the wing; its membrane follows rigidly, and hd's rewrite accepts the moved binds
        move = trans(0.5, 0, 0)
        worlds = {b["name"]: move @ np.array(b["world"]) for b in fit[1:]}
        bones = [bone(d["name"], d["parent"], np.array(d["world"])) for d in donor]
        self.assertEqual(sorted(author.set_bind(bones, worlds)), ["membrane", "wing"])

    def test_clip_scale_follows_the_dropped_bind_scale(self):
        # #509 review: the donor's clip scales a membrane as its bind did; with the bind made rigid, hd divides that
        # scale out of the clip, so a vertex weighted to the bone lands where it did on the donor, frame by frame
        from assetkit.monster3d.s5_death import ClipWriter
        from assetkit.view import gr2

        def curve(kind, controls, knots=None):
            f = {"CurveDataHeader_" + kind: dm.Obj(None, {"Format": 0, "Degree": 1 if knots else 0}), "Padding": 0,
                 "Controls": [dm.Obj(None, {"Real32": float(x)}) for x in controls]}
            if knots:
                f["Knots"] = [dm.Obj(None, {"Real32": float(t)}) for t in knots]
            return {"CurveData": dm.Variant(None, dm.Obj(None, f))}

        P = np.array([[4.9, 0.3, 0], [0, 4.9, 0], [0, 0, 4.9]])
        donor = trans(1, 2, 0) @ rot_z(40)
        donor[:3, :3] = donor[:3, :3] @ P
        bind = author.rigid(donor)
        ts = [0.0, 0.5, 1.0]
        keys = [P * (1 + 0.2 * t) for t in ts]                      # the clip breathes around the bind scale
        tracks = [{"Name": n, "OrientationCurve": curve("D4Constant32f", [0, 0, 0, 1]),
                   "PositionCurve": curve("D3Constant32f", [0, 0, 0]),
                   "ScaleShearCurve": curve(kind, np.ravel(ks), k)}
                  for n, kind, ks, k in (("keyed", "DaK32fC32f", keys, ts), ("held", "DaConstant32f", [P], None))]
        tracks.append(dict(tracks[1], Name="pos", PositionCurve=curve("DaK32fC32f", [0, 0, 0, 1, 1, 1], [0, 1])))
        cw = ClipWriter({"Animations": [{"TrackGroups": [{"TransformTracks": tracks}]}]})
        before = {tr["Name"]: tr["ScaleShearCurve"]["CurveData"] for tr in tracks}
        F = author.clip_scale_fix(donor, bind)
        self.assertIsNone(author.clip_scale_fix(donor, donor))     # a bind that kept its scale: the clip is left as is
        for tr in tracks[:2]:
            cw.scale_track(tr, F)
        vert = donor @ [0.2, 0.1, 0.05, 1]                          # a vertex skinned to the membrane, rest pose
        q, pos = rot_z(25)[:3, :3], np.array([1.0, 2.0, 0.5])       # the frame's rigid part (from the master's clip)
        for tr in tracks[:2]:
            for t in ts:
                K0 = gr2.sample_curve(before[tr["Name"]], t, 9).reshape(3, 3)
                K1 = gr2.sample_curve(tr["ScaleShearCurve"]["CurveData"], t, 9).reshape(3, 3)
                old = (np.r_[np.c_[q @ K0, pos], [[0, 0, 0, 1]]] @ np.linalg.inv(donor) @ vert)[:3]
                new = (np.r_[np.c_[q @ K1, pos], [[0, 0, 0, 1]]] @ np.linalg.inv(bind) @ vert)[:3]
                self.assertTrue(np.allclose(old, new, atol=1e-4), (tr["Name"], t, old, new))
                self.assertTrue(np.allclose(np.linalg.svd(K1, compute_uv=False),
                                            np.linalg.svd(K0 @ np.linalg.inv(P), compute_uv=False), atol=1e-4))

    def test_rewritten_track_skips_the_bind_scale_fix(self):
        # a scale-bound bone: a track the master rewrites stays unit scale; one left on the donor's clip gets the fix
        from assetkit.monster3d.s5_death import ClipWriter
        from assetkit.view import gr2

        def curve(kind, controls, knots=None):
            f = {"CurveDataHeader_" + kind: dm.Obj(None, {"Format": 0, "Degree": 1 if knots else 0}), "Padding": 0,
                 "Controls": [dm.Obj(None, {"Real32": float(x)}) for x in controls]}
            if knots:
                f["Knots"] = [dm.Obj(None, {"Real32": float(t)}) for t in knots]
            return {"CurveData": dm.Variant(None, dm.Obj(None, f))}

        P = np.diag([4.9, 4.9, 4.9])
        donor = trans(1, 2, 0)
        donor[:3, :3] = P
        F = author.clip_scale_fix(donor, author.rigid(donor))
        tracks = [{"Name": n, "OrientationCurve": curve("D4Constant32f", [0, 0, 0, 1]),
                   "PositionCurve": curve("DaK32fC32f", [0, 0, 0, 1, 1, 1], [0, 1]),
                   "ScaleShearCurve": curve("DaConstant32f", np.ravel(P))} for n in ("rewritten", "donor")]
        tracks[1]["PositionCurve"] = curve("D3Constant32f", [0, 0, 0])
        cw = ClipWriter({"Animations": [{"TrackGroups": [{"TransformTracks": tracks}]}]})
        author.write_track(cw, tracks[0], ([[0, 0, 0, 1]], [[0, 0, 0]], [0.0]), F)
        author.write_track(cw, tracks[1], None, F)
        scale = {tr["Name"]: gr2.sample_curve(tr["ScaleShearCurve"]["CurveData"], 0.0, 9).reshape(3, 3) for tr in tracks}
        np.testing.assert_allclose(scale["rewritten"], np.eye(3), atol=1e-6)     # not I @ F (the bind's inverse scale)
        np.testing.assert_allclose(scale["donor"], P @ F, atol=1e-5)
        np.testing.assert_allclose(np.linalg.svd(scale["donor"], compute_uv=False), [1, 1, 1], atol=1e-5)

    def test_split_sets_gives_each_material_its_triangles_and_textures(self):
        O = lambda **f: dm.Obj(None, f)  # noqa: E731
        maps = [O(Usage="AlbedoTexture", Map=O(Texture=O(FromFileName="donor_alb"))), O(Usage="ThresholdTexture", Map=O())]
        me = O(PrimaryTopology=O(Groups=[O(MaterialIndex=0, TriFirst=0, TriCount=5)]),
               MaterialBindings=[O(Material=O(Name="body", Maps=maps))])
        author.split_sets(me, np.array([0, 0, 0, 1, 2]), 3, "hd/x", "boss")
        self.assertEqual([(g["MaterialIndex"], g["TriFirst"], g["TriCount"]) for g in me["PrimaryTopology"]["Groups"]],
                         [(0, 0, 3), (1, 3, 1), (2, 4, 1)])
        alb = [b["Material"]["Maps"][0]["Map"]["Texture"]["FromFileName"] for b in me["MaterialBindings"]]
        self.assertEqual(alb, ["data/hd/x/boss_alb.texture", "data/hd/x/boss_s1_alb.texture", "data/hd/x/boss_s2_alb.texture"])
        self.assertEqual(maps[0]["Map"]["Texture"]["FromFileName"], "donor_alb")       # copies, the donor's stays
        with self.assertRaises(SystemExit):
            author.split_sets(me, np.array([1, 0, 0, 1, 2]), 3, "hd/x", "boss")

    def test_split_sets_lists_its_copies_in_the_file(self):
        # the game draws a group only through the file's root lists (#570: Lucion's head, set 1, was not drawn)
        O = lambda **f: dm.Obj(None, f)  # noqa: E731
        tex = O(FromFileName="donor_alb")
        mt = O(Name="body", Maps=[O(Usage="AlbedoTexture", Map=O(Texture=tex))])
        me = O(Name="m", PrimaryTopology=O(Groups=[O(MaterialIndex=0, TriFirst=0, TriCount=3)]),
               MaterialBindings=[O(Material=mt)])
        ms = lambda a, n: O(FirstIndex=a, Count=n, NameHash=0)  # noqa: E731
        me["ExtendedData"] = types.SimpleNamespace(obj=O(MaterialSets=[ms(0, 1), ms(1, 1)]))      # the donor's body / burned sets
        tree = O(Materials=[mt], Textures=[tex], Meshes=[me])
        self.assertEqual(author.unlisted(tree), [])
        author.split_sets(me, np.array([0, 0, 1]), 2, "hd/x", "boss")
        self.assertEqual(len(author.unlisted(tree)), 4)              # both copies and their textures: unlisted
        hidden = dm.Obj(None, dict(me.f))
        hidden["ExtendedData"] = types.SimpleNamespace(obj=O(MaterialSets=[ms(0, 1), ms(1, 1)]))
        self.assertEqual(author.hidden_groups(hidden), [1])                   # #570: the head, set 1, never drawn
        author.split_sets(me, np.array([0, 0, 1]), 2, "hd/x", "boss", tree)
        self.assertEqual(me["ExtendedData"].obj["MaterialSets"], [])
        self.assertEqual(author.unlisted(tree), [])

    def test_split_sets_skips_empty_groups(self):
        O = lambda **f: dm.Obj(None, f)  # noqa: E731
        me = O(PrimaryTopology=O(Groups=[O(MaterialIndex=0, TriFirst=0, TriCount=3)]),
               MaterialBindings=[O(Material=O(Name="body", Maps=[]))])
        author.split_sets(me, np.array([0, 0, 2]), 3, "hd/x", "boss")
        self.assertEqual([g["MaterialIndex"] for g in me["PrimaryTopology"]["Groups"]], [0, 2])
        self.assertEqual(len(me["MaterialBindings"]), 3)

    def test_quantise_cuts_alpha_and_keeps_shared_indices(self):
        pal = np.zeros((256, 3), np.uint8)
        pal[1:225] = np.linspace(0, 255, 224)[:, None].astype(np.uint8)
        pal[225:] = (255, 0, 0)        # act-specific rows are never picked
        rgba = np.zeros((2, 2, 4), np.uint8)
        rgba[0, 0] = (255, 0, 0, 255)
        rgba[0, 1] = (128, 128, 128, 255)
        rgba[1, 0] = (128, 128, 128, 40)
        idx = author.quantise(rgba, pal, 0.5)
        self.assertEqual(idx[1, 0], 0)
        self.assertEqual(idx[1, 1], 0)
        self.assertTrue(1 <= idx[0, 0] <= 224)
        self.assertAlmostEqual(int(pal[idx[0, 1], 0]), 128, delta=3)

    def test_manifest_hashes_inputs_and_every_output(self):
        import hashlib
        with tempfile.TemporaryDirectory() as t:
            t = Path(t)
            for rel, body in (("master.blend", b"blend"), ("m.json", b"{}"), ("exp/export.json", b'{"blender": "4.5.17"}'),
                              ("stage/overlay/hd/a.model", b"model"), ("data/global/x.dcc", b"dcc")):
                (t / rel).parent.mkdir(parents=True, exist_ok=True)
                (t / rel).write_bytes(body)
            (t / "image3d").mkdir()
            (t / "image3d" / "provenance.json").write_text('{"adapter": "hunyuan21", "licence": "Tencent"}')
            for rel in ("game/hd/NU.png", "game/hd/NU_full.png", "game/legacy/DT.png", "game/legacy/NU.png"):
                (t / rel).parent.mkdir(parents=True, exist_ok=True)
                (t / rel).write_bytes(rel.encode())
            sh = lambda b: __import__("hashlib").sha256(b).hexdigest()  # noqa: E731
            (t / "game" / "check.json").write_text(json.dumps({  # hd/NU.png on disk but not in this report: not listed
                "hd": {"missing": ["A2", "NU"], "captured": {}},
                "legacy": {"missing": [], "captured": {
                    "NU": {"crop": "NU.png", "sha256": sh(b"game/legacy/NU.png")},
                    "DT": {"crop": "DT.png", "sha256": sh(b"older crop")},
                    "DD": {"crop": "DD.png", "sha256": sh(b"missing crop")}}}}))
            out = t / "data" / "manifest.json"
            cfg = dict(common.MONSTER, name="t", donor="megademon1")
            with mock.patch.object(common, "MONSTER_FILE", str(t / "m.json")), mock.patch.object(common, "MONSTER", cfg):
                author.cmd_manifest([str(t / "master.blend"), str(t / "exp"), str(t / "stage"), str(t / "data"), str(out)])
            man = json.loads(out.read_text())
        sha = lambda b: hashlib.sha256(b).hexdigest()  # noqa: E731
        self.assertEqual(man["blender"], "4.5.17")
        self.assertEqual(man["inputs"]["master.blend"], sha(b"blend"))
        self.assertEqual(man["inputs"]["monster.json"], sha(b"{}"))
        self.assertEqual([(f["root"], f["path"], f["sha256"]) for f in man["outputs"]],
                         [("overlay", "hd/a.model", sha(b"model")), ("data", "global/x.dcc", sha(b"dcc"))])
        self.assertIn("commit", man["toolkit"])
        self.assertEqual(man["mesh_generation"], {"adapter": "hunyuan21", "licence": "Tencent"})
        self.assertEqual(man["game_check"]["missing"], {"hd": ["A2", "NU"], "legacy": []})
        self.assertEqual([(c["path"], c["sha256"], c["matches_check"]) for c in man["game_check"]["crops"]],
                         [("legacy/NU.png", sha(b"game/legacy/NU.png"), True),
                          ("legacy/DT.png", sha(b"game/legacy/DT.png"), False),
                          ("legacy/DD.png", None, False)])

    def test_legacy_writes_cof_and_dcc_that_check_out(self):
        modes = {"NU": {"clip": "neutral", "frames": 3, "speed": 128},
                 "A1": {"clip": "attack1", "frames": 4, "speed": 200, "events": {"2": 1}}}
        cfg = common.load_monster(data={"name": "t", "donor": "d", "token": "zz", "modes": modes,
                                        "legacy": {"dirs": 2, "canvas": [40, 40], "anchor": [20, 35]}})
        pal = np.zeros((256, 3), np.uint8)
        pal[1:225] = np.stack([np.arange(224), 255 - np.arange(224), np.full(224, 90)], 1)
        with tempfile.TemporaryDirectory() as tmp:
            rd, data = Path(tmp) / "render", Path(tmp) / "data"
            for mode, mm in modes.items():
                (rd / mode).mkdir(parents=True)
                for d in range(2):
                    for f in range(mm["frames"]):
                        im = np.zeros((80, 80, 4), np.uint8)     # ss 2
                        im[30 + 4 * f:66, 30 + 4 * d:50, :] = (200, 60, 90, 255)
                        Image.fromarray(im).save(rd / mode / ("d%d_f%02d.png" % (d, f)))
            (rd / "render.json").write_text(json.dumps({"ss": 2, "anchor": [20, 35], "modes": {k: {} for k in modes}}))
            with mock.patch.object(common, "MONSTER", cfg), mock.patch.object(common, "NAME", "t"), \
                    mock.patch.object(author, "palette", lambda name: pal):
                author.cmd_legacy([str(rd), str(data)])
            mdir = data / "global" / "monsters" / "zz"
            c = classic.read_cof((mdir / "cof" / "zza1hth.cof").read_bytes())
            self.assertEqual((c.frames, c.dirs, c.speed, c.events[2]), (4, 2, 200, 1))
            d = dcc.decode((mdir / "tr" / "zztrlita1hth.dcc").read_bytes())
            self.assertEqual((len(d), len(d[0][4])), (2, 4))
            x, y, w, h, px = d[0][4][0]
            self.assertEqual((x, y, w, h), (15 - 20, 15 - 35, 10, 18))
            self.assertTrue(all(1 <= p <= 224 for p in px))
            self.assertEqual((mdir / "cof" / "palshift.dat").read_bytes(), bytes(range(256)) * 8)


if __name__ == "__main__":
    unittest.main()


class DonorLods(unittest.TestCase):
    def test_missing_lods_use_the_last_one(self):
        from assetkit.monster3d import s0_base
        with tempfile.TemporaryDirectory() as t:
            d = Path(t)
            for k in range(4):   # diablo: lod0-3
                (d / ("torso_lod%d.model" % k)).write_bytes(b"x")
            self.assertEqual(s0_base.lod_template(d, "torso", 2).name, "torso_lod2.model")
            self.assertEqual(s0_base.lod_template(d, "torso", 4).name, "torso_lod3.model")
            with self.assertRaises(FileNotFoundError):
                s0_base.lod_template(d, "base_body", 0)


class RootTranslation(unittest.TestCase):
    """author.root_to_children: the game drops the root bone's translation (knowledge/hd-graphics.md E1)."""

    @staticmethod
    def world(q, p):
        x, y, z, w = q
        M = np.eye(4)
        M[:3, :3] = [[1 - 2 * (y * y + z * z), 2 * (x * y - z * w), 2 * (x * z + y * w)],
                     [2 * (x * y + z * w), 1 - 2 * (x * x + z * z), 2 * (y * z - x * w)],
                     [2 * (x * z - y * w), 2 * (y * z + x * w), 1 - 2 * (x * x + y * y)]]
        M[:3, 3] = p
        return M

    def test_lift_moves_to_children(self):
        s = np.sqrt(0.5)
        Q = np.array([[[0, s, 0, s], [0, 0, 0, 1], [0, 0, 0, 1], [0, 0, 0, 1]]] * 2, float)   # root turned 90 deg about y
        P = np.array([[[0, 0, 0], [0.2, 1, 0], [-0.2, 1, 0], [0, 0.5, 0]],
                      [[0, 1.7, 0.3], [0.2, 1, 0], [-0.2, 1, 0], [0, 0.5, 0]]], float)    # frame 1: a lift on the root
        parent, rest = [-1, 0, 0, 1], [np.zeros(3)] * 4
        before = [[self.world(Q[t, 0], P[t, 0]) @ self.world(Q[t, c], P[t, c]) for c in (1, 2)] for t in range(2)]
        P2, moved = author.root_to_children(Q, P, parent, rest)
        np.testing.assert_allclose(P2[:, 0], 0, atol=1e-12)                    # the root at rest in every frame
        self.assertEqual(moved, {0: (1.7, 2)})
        for t in range(2):                                                     # the children (and all below) unchanged
            for k, c in enumerate((1, 2)):
                np.testing.assert_allclose(self.world(Q[t, 0], P2[t, 0]) @ self.world(Q[t, c], P2[t, c]), before[t][k],
                                           atol=1e-9)
        np.testing.assert_allclose(P2[:, 3], P[:, 3])                          # a grandchild is not touched

    def test_still_root(self):
        Q = np.tile([0, 0, 0, 1.0], (3, 2, 1))
        P = np.tile([[0, 0.1, 0], [0, 1, 0]], (3, 1, 1)).astype(float)
        P2, moved = author.root_to_children(Q, P, [-1, 0], [np.array([0, 0.1, 0]), None])
        self.assertEqual(moved, {})
        np.testing.assert_allclose(P2, P)
