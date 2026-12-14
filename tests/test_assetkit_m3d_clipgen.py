"""Parametric clip library (assetkit.monster3d.clips): pure parts, on a synthetic skeleton."""
import math
import unittest

from assetkit.monster3d import clips


def skeleton(arms=True, legs=True, tail=True, legs_on_root=False):
    """A biped: bones along z/x, names are arbitrary. Returns (classification, parents, heads)."""
    heads, parents, chains, bones = {}, {}, [], {}

    def add(name, parent, head, role, chain, **kw):
        heads[name], parents[name] = head, parent
        bones[name] = {"role": role, "chain": chain, "follows": chain, "weighted": True, **kw}

    add("r0", None, (0, 0, 0), "none", None)
    ax = [("c0", (0, 0, 5)), ("c1", (0, 0, 6)), ("c2", (0, 0, 7)), ("c3", (0, 0, 8)), ("c4", (0, 0, 9)), ("c5", (0, 0, 10))]
    p = "r0"
    for n, h in ax:
        add(n, p, h, "axial", "axial_C")
        p = n
    chains.append({"id": "axial_C", "role": "axial", "side": "C", "root": "c0", "bones": [n for n, _ in ax]})
    add("jawb", "c5", (0, -0.3, 9.8), "extra", None, follows="axial_C")
    for side, sx in (("L", 1), ("R", -1)):
        if legs:
            names = []
            for i, (n, z) in enumerate((("hip", 5), ("knee", 3), ("ankle", 1), ("toe", 0.2))):
                nm = "%s_%s" % (side, n)
                add(nm, ("r0" if legs_on_root else "c0") if i == 0 else names[-1], (sx * 0.5, 0, z), "leg", "leg_" + side)
                names.append(nm)
            chains.append({"id": "leg_" + side, "role": "leg", "side": side, "root": names[0], "bones": names})
        if arms:
            names = []
            for i, (n, x, z) in enumerate((("clav", 0.4, 9), ("up", 1.0, 9), ("fore", 3.0, 8), ("hand", 4.5, 7), ("tip", 4.6, 6.9))):
                nm = "%s_%s" % (side, n)
                add(nm, "c4" if i == 0 else names[-1], (sx * x, 0, z), "arm", "arm_" + side)
                names.append(nm)
            chains.append({"id": "arm_" + side, "role": "arm", "side": side, "root": names[0], "bones": names})
    if tail:
        names = []
        for i in range(4):
            add("t%d" % i, "c0" if i == 0 else "t%d" % (i - 1), (0, 0.5 * (i + 1), 5), "tail", "tail_C")
            names.append("t%d" % i)
        chains.append({"id": "tail_C", "role": "tail", "side": "C", "root": "t0", "bones": names})
    return {"schema": 1, "chains": chains, "bones": bones}, parents, heads


MODES = {"A1": {"clip": "attack1", "frames": 14, "speed": 200, "events": {"7": 1}},
         "S1": {"clip": "skill1", "frames": 10, "speed": 168, "events": {"7": 2}}}


class LoopSeamTest(unittest.TestCase):
    def test_loop_slopes_values(self):
        # wrapped central difference: the seam key's neighbours are the last span before it and the first after it
        self.assertEqual(clips.loop_slopes([0, 1, 2, 3], [5, 99, -7, 5]), [53, -6, -47, 53])
        self.assertEqual(clips.loop_slopes([0, 0.5, 1], [0, 2, 0]), [0, 0, 0])
        self.assertEqual(clips.loop_slopes([0, 1, 3, 4], [0, 1, 3, 0]), [-1, 1, -1 / 3, -1])

    def test_loop_channels_end_on_first_value(self):
        T, rig = clips.load_templates(), clips.describe(*skeleton())
        for name in ("walk", "neutral"):
            keys = clips.clip_keys(T, rig, name, MODES)
            for bone in {b for _, p, _ in keys for b in p}:
                for ch in range(6):      # channels: rot x/y/z sums and loc x/y/z
                    vs = [sum(d for a, d in k[1].get(bone, {}).get("rot", []) if a == "xyz"[ch]) if ch < 3
                          else k[1].get(bone, {}).get("loc", (0, 0, 0))[ch - 3] for k in keys]
                    self.assertAlmostEqual(vs[0], vs[-1], places=9, msg="%s %s ch%d" % (name, bone, ch))

    def test_cog_moves_every_root(self):
        rig = clips.describe(*skeleton(legs_on_root=True))
        self.assertEqual(rig["root"], "c0")
        self.assertEqual(rig["cog"], ["r0"])
        pose = clips.resolve(rig, {"cog": {"loc": [0, 0, -1]}})
        self.assertIn("r0", pose)
        self.assertNotIn("c0", pose)

    @staticmethod
    def moved(heads, pose, b, x):
        """World position of point x carried by parentless bone b: R (x - h_b) + h_b + loc (as clips_bl.apply poses it)."""
        r = clips.rotate(pose[b]["rot"], [x[i] - heads[b][i] for i in range(3)])
        return [r[i] + heads[b][i] + pose[b].get("loc", (0, 0, 0))[i] for i in range(3)]

    def test_cog_pivot_is_axial_root_head(self):
        cls, parents, heads = skeleton()
        rig = clips.describe(cls, parents, heads)
        self.assertEqual(rig["cog"], ["r0"])
        pose = clips.resolve(rig, {"cog": {"rot": [["x", 84], ["y", 82], ["x", 70]]}})
        for a, b in zip(self.moved(heads, pose, "r0", heads["c0"]), heads["c0"]):
            self.assertAlmostEqual(a, b, places=9)       # the pelvis stays put; the ground-level root swings
        # a rig whose only root is the axial root: no offset, as before the cog change
        p2 = {b: (None if b == "c0" else p) for b, p in parents.items() if b != "r0"}
        h2 = {b: v for b, v in heads.items() if b != "r0"}
        rig2 = clips.describe(cls, p2, h2)
        self.assertEqual(rig2["cog"], ["c0"])
        self.assertEqual(clips.resolve(rig2, {"cog": {"rot": [["x", 45]], "loc": [0, 0, -1]}})["c0"]["loc"],
                         (0, 0, -rig2["height"] / 10))

    def test_cog_roots_stay_together(self):
        cls, parents, heads = skeleton()
        parents = dict(parents, L_hip=None)      # a second parentless root, head away from the first
        rig = clips.describe(cls, parents, heads)
        self.assertEqual(set(rig["cog"]), {"r0", "L_hip"})
        pose = clips.resolve(rig, {"cog": {"rot": [["x", 45], ["y", 25], ["z", 30]], "loc": [0.3, 0, -1]}})
        for x in ((0, 0, 0), (1, 2, 3), heads["c3"]):
            a, b = self.moved(heads, pose, "r0", x), self.moved(heads, pose, "L_hip", x)
            for u, v in zip(a, b):
                self.assertAlmostEqual(u, v, places=9)

class ClipsTest(unittest.TestCase):
    def setUp(self):
        self.T = clips.load_templates()
        self.rig = clips.describe(*skeleton())

    def test_describe_reads_roles_not_names(self):
        r = self.rig
        self.assertEqual((r["posture"], r["gait"], r["root"], r["jaw"]), ("upright", "biped", "c0", "jawb"))
        self.assertEqual(r["spine"] + r["neck"], ["c1", "c2", "c3", "c4", "c5"])
        arm = next(l for l in r["limbs"] if l["role"] == "arm")
        self.assertEqual(arm["joints"], {"upper": arm["joints"]["upper"], "lower": arm["joints"]["lower"], "end": arm["joints"]["end"]})
        self.assertNotIn("clav", arm["joints"]["upper"])      # the short root segment is skipped

    def test_chain_tip_total_is_spread_not_accumulated(self):
        for kind in ("even", "tip", "root"):
            self.assertAlmostEqual(sum(clips.spread(40, 5, kind)), 40)
        pose = clips.chain_pose(["a", "b", "c"], {"rot": [["z", 60, "tip"]]})
        self.assertAlmostEqual(sum(d for b in pose.values() for _, d in b["rot"]), 60)

    def test_event_frame_sets_the_contact_key(self):
        keys = clips.clip_keys(self.T, self.rig, "attack1", MODES)
        self.assertIn(0.5, [round(k[0], 6) for k in keys])
        cast = clips.clip_keys(self.T, self.rig, "skill1", MODES)
        self.assertIn(0.7, [round(k[0], 6) for k in cast])

    def test_event_outside_clip_is_refused(self):
        with self.assertRaises(ValueError):
            clips.event_check(14, 14)
        self.assertEqual(clips.event_check(0, 10), 0.2)

    def test_every_template_clip_keys_inside_the_clip(self):
        for name in ("neutral", "walk", "attack1", "skill1", "gethit", "death", "dead", "knockback"):
            keys = clips.clip_keys(self.T, self.rig, name, MODES)
            ts = [k[0] for k in keys]
            self.assertEqual((min(ts), max(ts)), (0.0, 1.0), name)
            self.assertEqual(ts, sorted(ts), name)

    def test_death_is_grounded_after_the_fall_and_dead_is_held_grounded(self):
        keys = clips.clip_keys(self.T, self.rig, "death", MODES)
        self.assertFalse(keys[0][2])
        self.assertTrue(keys[-1][2])
        self.assertTrue(all(g for _, _, g in clips.clip_keys(self.T, self.rig, "dead", MODES)))

    def test_missing_limbs_still_animate(self):
        for kw in ({"arms": False}, {"legs": False}, {"arms": False, "legs": False, "tail": False}):
            rig = clips.describe(*skeleton(**kw))
            for name in ("neutral", "walk", "attack1", "skill1", "gethit", "death"):
                keys = clips.clip_keys(self.T, rig, name, MODES)
                self.assertTrue(any(p for _, p, _ in keys), (kw, name))
        self.assertEqual(clips.describe(*skeleton(legs=False))["gait"], "floating")

    def test_right_side_mirrors_y_and_z_turns(self):
        arms = [l for l in self.rig["limbs"] if l["role"] == "arm"]
        pose = clips.resolve(self.rig, {"arm.*": {"upper": [["y", 30], ["x", 10]]}})
        by = {l["side"]: dict(pose[l["joints"]["upper"]]["rot"]) for l in arms}
        self.assertEqual((by["L"]["y"], by["R"]["y"], by["L"]["x"], by["R"]["x"]), (30, -30, 10, 10))

    def test_style_knobs_scale_the_attack(self):
        def amp(style):
            k = clips.clip_keys(self.T, self.rig, "attack1", MODES, style)
            return max(abs(d) for _, p, _ in k for s in p.values() for _, d in s["rot"])
        self.assertGreater(amp({"aggression": 1.5}), amp({}))

    def test_gait_legs_alternate(self):
        legs = [l for l in self.rig["limbs"] if l["role"] == "leg"]
        a, b = (clips.gait(self.rig, self.T, 0.0)[l["joints"]["upper"]]["rot"][0][1] for l in legs)
        self.assertAlmostEqual(a, -b)

    def test_style_knobs_are_clamped_and_validated(self):
        self.assertEqual(clips.knobs({"weight": 9})["weight"], 2.0)
        self.assertEqual(clips.knobs({"speed": 0.01})["speed"], 0.5)
        self.assertAlmostEqual(clips.knobs({"weight": 2})["lightness"], 0.5)
        for bad in ({"weight": 0}, {"speed": -1}, {"aggression": "high"}, {"mood": 1}, {"weight": True}):
            with self.assertRaises(ValueError, msg=str(bad)):
                clips.knobs(bad)

    def test_moved_event_key_is_reported(self):
        notes = []
        modes = {"A1": {"clip": "attack1", "frames": 10, "speed": 200, "events": {"1": 1}}}
        keys = clips.clip_keys(self.T, self.rig, "attack1", modes, None, notes)
        self.assertIn(0.2, [round(k[0], 6) for k in keys])
        self.assertEqual([(n["clip"], n["wanted"], n["key"]) for n in notes], [("attack1", 0.1, 0.2)])
        notes.clear()
        clips.clip_keys(self.T, self.rig, "attack1", MODES, None, notes)
        self.assertEqual(notes, [])

    def test_modes_sharing_a_clip_must_agree_on_the_event(self):
        modes = {"A1": {"clip": "attack1", "frames": 14, "speed": 200, "events": {"7": 1}},
                 "A2": {"clip": "attack1", "frames": 10, "speed": 200, "events": {"5": 1}}}
        self.assertEqual(clips.event_fraction(self.T, "attack", modes, "attack1"), 0.5)
        modes["A2"]["events"] = {"6": 1}
        with self.assertRaises(ValueError):
            clips.event_fraction(self.T, "attack", modes, "attack1")

    def test_absent_chains_are_left_out(self):
        cls, par, heads = skeleton()
        rig = clips.describe(cls, par, heads, {"arm_L": {"present": False}, "tail_C": {"present": False}})
        self.assertEqual([(l["role"], l["side"]) for l in rig["limbs"] if l["role"] == "arm"], [("arm", "R")])
        self.assertEqual(rig["tails"], [])


if __name__ == "__main__":
    unittest.main()


class HdClips(unittest.TestCase):
    def test_hd_clips_join_the_hd_modes_only(self):
        m = {"donor": "diablo", "modes": {"RN": {"clip": "run", "frames": 13, "speed": 256, "from": "run"}},
             "hd_clips": {"dash": {"from": "run", "donor": "megademon1", "hd_length": 0.6}}}
        self.assertEqual(clips.hd_modes(m)["hd:dash"]["clip"], "dash")
        self.assertEqual(list(m["modes"]), ["RN"])
        self.assertEqual(clips.native_plan(m)["dash"]["donor"], "megademon1")
        self.assertNotIn("fit", clips.native_plan(m)["dash"])
        self.assertAlmostEqual(clips.clip_length(m, "dash"), 0.6)
        self.assertEqual(clips.native_donors(m), ["diablo", "megademon1"])
        self.assertEqual(clips.chain_donor_clip("dash", {"run", "walk", "neutral"}), "run")
        with self.assertRaises(ValueError):
            clips.hd_modes({"hd_clips": {"dash": {"from": "run"}}})


class ChainDonorClips(unittest.TestCase):
    def test_override_applies_to_one_action_and_one_selector(self):
        monster = {"native": {"chains": {"wing": "donor", "tail_L": "donor"},
                              "chain_clips": {"wing": {"dash": "attack1"}, "tail_L": {"dash": "neutral"}}}}
        available = {"run", "walk", "attack1", "neutral"}
        self.assertEqual(clips.chain_donor_for_role(monster, "wing", "dash", available), "attack1")
        self.assertEqual(clips.chain_donor_for_role(monster, "tail_L", "dash", available), "neutral")
        self.assertEqual(clips.chain_donor_for_role(monster, "wing", "walk", available), "walk")
        self.assertEqual(clips.chain_donor_for_role({}, "wing", "dash", available), "run")

    def test_override_can_inherit_from_an_alias_source(self):
        monster = {"aliases": {"charge": "dash", "rush": "dash"},
                   "native": {"chains": {"wing": "donor"},
                              "chain_clips": {"wing": {"dash": "attack1", "rush": "neutral"}}}}
        available = {"run", "attack1", "neutral"}
        self.assertEqual(clips.chain_donor_for_role(monster, "wing", "charge", available), "attack1")
        self.assertEqual(clips.chain_donor_for_role(monster, "wing", "rush", available), "neutral")

    def test_missing_override_names_the_selector_action_and_donor(self):
        monster = {"native": {"chains": {"wing": "donor"}, "chain_clips": {"wing": {"dash": "attack1"}}}}
        with self.assertRaisesRegex(ValueError, "wing clip dash requests 'attack1', which donor donor lacks"):
            clips.chain_donor_for_role(monster, "wing", "dash", {"neutral", "run"})


class Calm(unittest.TestCase):
    def test_idle_calms_death_settles_dead_holds(self):
        m = {"aliases": {"fidget": "neutral"}}
        self.assertEqual(clips.calm(m, "neutral"), (0.3, 0.3))
        self.assertEqual(clips.calm(m, "attack1"), (1.0, 1.0))
        self.assertEqual(clips.calm(m, "dead")[1], 0.0)
        self.assertEqual([clips.calm_at(clips.calm(m, "death")[1], u) for u in (0, 1)], [1.0, 0.0])
        self.assertEqual(clips.calm({"calm": {"neutral": [0.5, 0.1]}}, "neutral"), (0.5, 0.1))


    def test_drape_lays_a_standing_bone_down(self):
        # #570: Lucion's tails stood in arches over his corpse; draped they fall to the floor and lie along it
        d = clips.drape_dir((0.0, 1.0, 2.0), 1.0, drop=1.0)
        self.assertAlmostEqual(math.hypot(*d), math.hypot(1.0, 2.0))
        self.assertGreater(d[1], 0)
        self.assertAlmostEqual(d[2], -1.0)                                   # its tail ends on the floor
        self.assertAlmostEqual(clips.drape_dir((0.0, 1.0, 2.0), 1.0, drop=0.0)[2], 0.0)   # on the floor: level
        self.assertEqual(clips.drape_dir((0.0, 1.0, 2.0), 0.0), (0.0, 1.0, 2.0))
        self.assertEqual(clips.drape_dir((0.0, 0.0, 1.0), 1.0), (0.0, 0.0, 1.0))

    def test_chain_rest_pull_per_clip(self):
        m = {"aliases": {"charge": "dash"}, "native": {"chain_pose": {"dash": 0.4}}}
        self.assertEqual([clips.chain_rest_pull(m, c) for c in ("dash", "charge", "walk")], [0.4, 0.4, 1.0])
        self.assertEqual(clips.by_clip({"death": 1.0}, {"dying": "death"}, "dying", 0.0), 1.0)   # drape reads aliases too

class NativeTiming(unittest.TestCase):
    MON = {"donor": "d", "modes": {
        "A1": {"clip": "attack1", "frames": 10, "speed": 256, "events": {"4": 1}, "from": "attack1", "from_event": 0.6},
        "NU": {"clip": "neutral", "frames": 15, "speed": 180, "from": "neutral", "hd_length": 2.5},
        "DT": {"clip": "death", "frames": 30, "speed": 130, "from": "death", "donor": "other", "span": [0.2, 0.8]},
        "WL": {"clip": "walk", "frames": 12, "speed": 180}}}

    def test_plan_anchor_and_donors(self):
        p = clips.native_plan(self.MON)
        self.assertEqual(sorted(p), ["attack1", "death", "neutral"])            # walk stays a template clip
        self.assertEqual(p["attack1"]["anchor"], (0.6, 0.4))
        self.assertEqual(p["death"]["donor"], "other")
        self.assertEqual(p["neutral"]["donor"], "d")
        self.assertEqual(clips.native_donors(self.MON), ["d", "other"])
        with self.assertRaises(ValueError):
            clips.native_donors({"modes": {"A1": {"from": "attack1"}}})
        with self.assertRaises(ValueError):
            clips.native_plan({"modes": {"X": dict(self.MON["modes"]["DT"], span=[0.8, 0.2])}})

    def test_fit_span_caps_the_rate_around_the_contact(self):
        # diablo's 0.77 s attack1, contact at 0.5625, on a 0.4 s mode with its event at 0.4
        a, b = clips.fit_span([0.0, 1.0], (0.5625, 0.4), 0.77, 0.4, 1.25)
        self.assertAlmostEqual((0.5625 - a) * 0.77 / (0.4 * 0.4), 1.25)            # lead-in at the cap
        self.assertAlmostEqual((b - 0.5625) * 0.77 / (0.6 * 0.4), 1.25)            # follow-through too
        self.assertEqual(clips.fit_span([0.0, 1.0], (0.5, 0.5), 0.5, 0.64), [0.0, 1.0])   # slow enough: kept
        p = clips.native_plan(self.MON)
        self.assertAlmostEqual(p["attack1"]["fit"][0], 0.4)
        self.assertNotIn("fit", p["neutral"])                                        # hd_length: the author's choice

    def test_warp_lands_the_contact_on_the_event(self):
        span, anchor = (0.0, 1.0), (0.6, 0.4)
        self.assertAlmostEqual(clips.warp(0.4, span, anchor), 0.6)
        self.assertAlmostEqual(clips.warp(0.0, span, anchor), 0.0)
        self.assertAlmostEqual(clips.warp(1.0, span, anchor), 1.0)
        self.assertAlmostEqual(clips.warp(0.5, (0.2, 0.8)), 0.5)
        us = [i / 20 for i in range(21)]
        self.assertTrue(all(clips.warp(a, span, anchor) <= clips.warp(b, span, anchor) for a, b in zip(us, us[1:])))

    def test_lengths(self):
        self.assertAlmostEqual(clips.clip_length(self.MON, "neutral"), 2.5)                # hd_length wins
        self.assertAlmostEqual(clips.clip_length(self.MON, "attack1"), 0.4)                 # 10 frames at 256
        self.assertAlmostEqual(clips.clip_length(dict(self.MON, aliases={"fidget": "neutral"}), "fidget"), 2.5)


class Secondary(unittest.TestCase):
    def test_whip_share_root_light_tip_heavy(self):
        sh = clips.whip_share({"a": 0, "b": 1, "c": 2, "c2": 2})
        self.assertAlmostEqual(sh["a"] + sh["b"] + sh["c"], 1.0)                        # one path sums to the tip total
        self.assertLess(sh["a"], sh["b"])
        self.assertEqual(sh["c"], sh["c2"])

    def test_soft_clamp_and_wave(self):
        self.assertAlmostEqual(clips.soft_clamp(1.0, 35), 1.0, places=2)
        self.assertLess(clips.soft_clamp(500, 35), 35)
        a = [clips.wave_deg(t, 2.0, 2, 10, 0, 30, 0.25) for t in (0.0, 2.0)]
        self.assertAlmostEqual(a[0], a[1])                                                  # whole cycles: seamless loop
        self.assertNotAlmostEqual(clips.wave_deg(0.3, 2.0, 1, 10, 0, 30, 0), clips.wave_deg(0.3, 2.0, 1, 10, 2, 30, 0))
        self.assertNotEqual(clips.chain_phase("wing_L"), clips.chain_phase("wing_R"))
