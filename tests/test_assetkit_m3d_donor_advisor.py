import contextlib
import io
import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import numpy as np

from assetkit.monster3d import clips, donor_advisor
from assetkit.view import gr2


def state(state_id, mode_id, name, binding=None, skill=-1):
    return {"stateId": state_id, "modeId": mode_id, "_name": name, "skillIndex": skill, "stepIndex": 0,
            "animationBindings": binding or {}}


def inventory():
    return {"rig": {"chains": [{"id": "wing_L", "role": "wing", "side": "L"},
                              {"id": "wing_R", "role": "wing", "side": "R"},
                              {"id": "tail_C", "role": "tail", "side": "C"}]},
            "author_body_template": {"lods": [0, 2]}}


class DonorAdvisorTests(unittest.TestCase):
    def test_slots_states_and_chains_are_compared_to_the_brief(self):
        states = {"states": [
            state(2, 100, "Walk", {"1hs": ["walk"]}),
            state(7, 7, "Cast", {"hth": ["missing"]}),
            state(31, 14, "NativeSkill", {"1hs": ["reserved"]}, skill=8),
            state(32, 14, "Placeholder"),
        ]}
        native = {n: gr2.Clip(n, 1.0, {}) for n in ("walk", "reserved", "spare")}
        brief = {"modes": {"WL": {"clip": "walk"}, "SC": {"clip": "cast"}, "RN": {"clip": "run"}},
                 "aliases": {"reserved": "walk"},
                 "skills": {"9": {"clips": ["cast"]}, "8": {"clips": ["missing_action"], "state": 31}}}
        result = donor_advisor.compare(inventory(), states, native, brief, {"wing": 3})
        self.assertEqual(result["unbound_native_clips"], ["spare"])
        self.assertEqual(result["bindings_without_native_clip"], ["missing"])
        self.assertEqual(result["unbound_sequence_states"], [32])
        self.assertEqual(result["states"][2]["skill_index"], 8)
        self.assertEqual(result["states"][2]["weapon_bindings"], {"1hs": ["reserved"]})
        self.assertEqual(states["states"][2]["animationBindings"], {"1hs": ["reserved"]})
        self.assertEqual(result["states"][0]["weapon_bindings"], {"1hs": ["walk"]})
        fit = result["brief"]
        self.assertEqual(fit["chain_shortfalls"], {"wing": 1})
        self.assertEqual(fit["surplus_chain_options"], {"tail": {"count": 1, "candidate_ids": ["tail_C"]}})
        self.assertEqual(fit["modes_without_state"], ["RN"])
        self.assertEqual(fit["modes_without_native_weapon_binding"], ["WL"])
        self.assertEqual(fit["clips_without_named_slot"], ["cast", "run"])
        self.assertEqual(fit["reusable_clip_slots"], ["spare"])
        self.assertEqual(fit["clip_slot_shortfall"], 1)
        self.assertEqual(fit["skill_clips_without_actions"], ["missing_action"])
        self.assertEqual(fit["skill_state_plan"], {"9": 32, "8": 31})
        self.assertEqual(fit["lods_without_native_body_model"], [1, 3, 4])
        self.assertEqual(states["states"][3]["animationBindings"], {})

    def test_alias_actions_and_slot_names_are_reserved_for_sequence_skills(self):
        native = {n: gr2.Clip(n, 1.0, {}) for n in ("neutral", "special", "skill2")}
        brief = {"modes": {"NU": {"clip": "neutral"}, "SC": {"clip": "cast"}},
                 "aliases": {"skill2": "special", "orphan": "special"},
                 "skills": {"9": {"clips": ["special", "skill2", "orphan"]}}}
        states = {"states": [state(31, 14, "Placeholder")]}
        fit = donor_advisor.compare(inventory(), states, native, brief, {})["brief"]
        self.assertEqual(fit["clips_without_named_slot"], ["cast"])
        self.assertEqual(fit["reusable_clip_slots"], [])
        self.assertEqual(fit["clip_slot_shortfall"], 1)
        self.assertEqual(fit["skill_clips_without_actions"], [])
        self.assertEqual(fit["skill_clips_without_slot"], ["orphan"])

    def test_alias_sources_of_disabled_modes_are_spare_slots(self):
        # no WL/GH mode: the walk and gethit slots only name alias sources, so they host the missing clips (as author hd)
        native = {n: gr2.Clip(n, 1.0, {}) for n in ("neutral", "walk", "walk2", "gethit", "knockback", "cast")}
        brief = {"modes": {"NU": {"clip": "neutral"}, "A1": {"clip": "attack1"}, "S2": {"clip": "skill2"},
                           "SC": {"clip": "cast"}},
                 "aliases": {"walk2": "walk", "knockback": "gethit"}}
        self.assertEqual(clips.reserved_slots(brief), {"neutral", "attack1", "skill2", "cast", "walk2", "knockback"})
        fit = donor_advisor.compare(inventory(), None, native, brief, {})["brief"]
        self.assertEqual(fit["clips_without_named_slot"], ["attack1", "skill2"])
        self.assertEqual(fit["reusable_clip_slots"], ["gethit", "walk"])
        self.assertEqual(fit["clip_slot_shortfall"], 0)
        brief["modes"]["WL"] = {"clip": "walk"}            # an enabled mode keeps its slot
        fit = donor_advisor.compare(inventory(), None, native, brief, {})["brief"]
        self.assertEqual((fit["reusable_clip_slots"], fit["clip_slot_shortfall"]), (["gethit"], 1))
        brief["skills"] = {"9": {"clips": ["gethit"]}}     # so does a skill's clip
        self.assertEqual(clips.reserved_slots(brief) & {"gethit", "walk"}, {"gethit", "walk"})

    def test_missing_assets_leave_coverage_unknown_and_empty_sequence_is_a_gap(self):
        brief = {"modes": {"WL": {"clip": "walk"}}, "skills": {"9": {"clips": ["walk"]}}}
        for states, shortfall, modes in [(None, None, None), ({"states": []}, 1, ["WL"])]:
            with self.subTest(states=states):
                result = donor_advisor.compare({"rig": None, "author_body_template": None}, states, None, brief, {})
                self.assertIsNone(result["native_clips"])
                self.assertIsNone(result["unbound_native_clips"])
                self.assertIsNone(result["brief"]["chain_shortfalls"])
                self.assertIsNone(result["brief"]["clip_slot_shortfall"])
                self.assertIsNone(result["brief"]["skill_state_plan"])
                self.assertEqual(result["brief"]["modes_without_state"], modes)
                self.assertEqual(result["brief"]["sequence_state_shortfall"], shortfall)

    def test_rig_proportions_use_bind_positions_and_height(self):
        names = ["root", "pelvis", "head", "wing1", "wing2"]
        matrices = np.repeat(np.eye(4)[None], len(names), axis=0)
        matrices[:, :3, 3] = [[0, 0, 0], [0, 1, 0], [0, 4, 0], [1, 2, 0], [3, 2, 0]]
        skeleton = SimpleNamespace(names=names, parent=[-1, 0, 1, 2, 3], iwt=np.linalg.inv(matrices),
                                   idx={name: i for i, name in enumerate(names)})
        result = donor_advisor.rig_inventory(skeleton, ())
        self.assertEqual(result["joint_bounds"], {"width": 3, "depth": 0, "height": 4})
        wing = next(c for c in result["chains"] if c["role"] == "wing")
        self.assertEqual(wing["reach_over_height"], 0.5)

    def test_cli_preserves_mixed_sources_and_missing_candidate(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            enemy = root / "hd" / "character" / "enemy"
            enemy.mkdir(parents=True)
            for donor in ("first", "second"):
                (enemy / f"{donor}.json").write_text("{}", encoding="utf-8")
            brief = root / "brief.json"
            brief.write_text(json.dumps({
                "modes": {"WL": {"clip": "walk", "from": "native_walk", "frames": 8, "speed": 256},
                          "A1": {"clip": "attack", "from": "native_attack", "donor": "second",
                                 "frames": 8, "speed": 256}},
                "native": {"chains": {"wing_L": "second", "wing_R": "first"}},
            }), encoding="utf-8")

            def inspect(_fs, unit, _ignore=()):
                first_donor = unit.endswith("first.json")
                clips = ["native_walk"] if first_donor else ["native_attack"]
                gathered = inventory()
                gathered["unit"] = unit
                if first_donor:
                    gathered["rig"]["chains"] = [c for c in gathered["rig"]["chains"] if c["id"] != "wing_R"]
                return gathered, {"states": []}, {n: gr2.Clip(n, 1.0, {}) for n in clips}

            output = io.StringIO()
            with patch.object(donor_advisor, "inspect", side_effect=inspect), contextlib.redirect_stdout(output):
                rc = donor_advisor.main(["--root", tmp, "--requirements", str(brief), "first", "second", "absent"])
            self.assertEqual(rc, 0)
            first, second, absent = json.loads(output.getvalue())["candidates"]
            self.assertTrue(first["native_animation_sources"]["walk"]["present"])
            self.assertFalse(second["native_animation_sources"]["walk"]["present"])
            self.assertEqual(first["native_animation_sources"]["attack"],
                             second["native_animation_sources"]["attack"])
            self.assertTrue(first["native_animation_sources"]["attack"]["present"])
            self.assertEqual(first["native_chain_sources"]["wing_L"]["candidate_chains"], ["wing_L"])
            self.assertEqual(second["native_chain_sources"]["wing_R"]["candidate_chains"], [])
            self.assertEqual(first["brief"]["chain_shortfalls"], {"wing_R": 1})
            self.assertEqual(second["brief"]["chain_shortfalls"], {})
            self.assertNotIn("wing", second["brief"]["surplus_chain_options"])
            self.assertEqual(absent["missing_inspection_data"], ["unit JSON"])
            self.assertNotIn(tmp, output.getvalue())


if __name__ == "__main__":
    unittest.main()
