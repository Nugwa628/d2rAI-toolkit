"""modkit.hd.unresolved_bindings: an HD state that binds an animation its state machine does not declare."""
import unittest

from modkit import hd


def lucion(dash: str) -> dict:
    """Lucion's machine: animations stop at skill4; the dash state (skill 644) binds `dash`."""
    names = ["neutral", "walk", "run", "attack1", "skill1", "skill2", "skill3", "skill4"]
    return {"animations": [{"type": "AnimationItem", "name": n} for n in names],
            "states": [{"_name": "Neutral", "modeId": 1, "animationBindings": {"hth": ["neutral"]}},
                       {"_name": "Skill_LucionDash", "modeId": 14, "skillIndex": 644, "animationBindings": {"hth": [dash]}},
                       {"_name": "Unbound", "modeId": 0}]}


class UnresolvedBindings(unittest.TestCase):
    def test_undeclared_skill5_is_reported(self):
        self.assertEqual(hd.unresolved_bindings(lucion("skill5")), [("Skill_LucionDash", "skill5")])

    def test_declared_run_passes(self):
        self.assertEqual(hd.unresolved_bindings(lucion("run")), [])


if __name__ == "__main__":
    unittest.main()
