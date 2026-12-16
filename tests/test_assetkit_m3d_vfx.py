"""Game-free checks on the native author JSON structures."""
import copy
import unittest

from assetkit.monster3d import vfx_wiring as hd


class Timelines(unittest.TestCase):
    def setUp(self):
        self.spec = dict(clip="spell", particle="data/f.particles", bone="socket", name="flash",
                         start=.3, duration=.2, offset=[1, 2, 3], models=["data/m.model"],
                         textures=["data/t.texture"])
        self.sound = {"type": "PlaySound", "name": "flash"}
        self.timeline = {"timelines": {"skill1": {"animationEvents": [self.sound]}}}
        self.unit = {"dependencies": {"models": [{"path": "data/M.model"}]}}

    def wire(self, *events):
        hd.wire_events(self.unit, self.timeline, events, {"skill1": .5, "death": 1},
                       ["socket"], {"skill1": "spell"})

    def test_merge_rewire_and_dependencies(self):
        death = dict(self.spec, clip="death", state="fall")
        self.wire(self.spec, death)
        previous = copy.deepcopy(self.timeline)
        self.wire(self.spec, death)
        self.assertEqual(self.timeline, previous)
        for doc in (self.unit, self.timeline):
            for key in ("models", "textures", "particles"):
                self.assertEqual(len(doc["dependencies"][key]), 1)
        sound, event = self.timeline["timelines"]["skill1"]["animationEvents"]
        self.assertEqual(sound, self.sound)
        self.assertEqual(event["type"], "SpawnVFX")
        params = {p["parameterName"]: p["value"] for p in event["eventParams"]}
        self.assertEqual(params["translationOffset"], dict(x=1, y=2, z=3))
        self.assertEqual(self.timeline["timelines"]["fall"]["duration"], 1)

    def test_reject_invalid(self):
        for change in (dict(start=-1), dict(duration=.21), dict(offset=[1]), dict(clip="other"),
                       dict(bone="absent"), dict(particle="data/../f.particles"), dict(models=["bad"])):
            with self.subTest(change=change), self.assertRaises(ValueError):
                self.wire(dict(self.spec, **change))
        with self.assertRaises(ValueError):
            self.wire(self.spec, self.spec)

    def test_check_detects_missing_preload_or_modified_event(self):
        self.wire(self.spec)
        args = (self.unit, self.timeline, [self.spec], {"skill1": .5}, {"skill1": "spell"})
        hd.check_events(*args)
        self.unit["dependencies"]["textures"].clear()
        with self.assertRaisesRegex(ValueError, "textures"):
            hd.check_events(*args)
        self.wire(self.spec)
        self.timeline["timelines"]["skill1"]["animationEvents"][-1]["duration"] = .1
        with self.assertRaisesRegex(ValueError, "SpawnVFX"):
            hd.check_events(*args)

    def test_missing_author_report(self):
        import tempfile
        from unittest.mock import patch
        try:
            from assetkit.monster3d import author
        except ImportError as exc:
            self.skipTest(str(exc))
        with tempfile.TemporaryDirectory() as stage, patch.object(author.common, "need_monster",
                                                                  return_value={"vfx": [self.spec]}):
            with self.assertRaisesRegex(SystemExit, "missing .*author.json.*author hd"):
                author.cmd_check([stage, stage])
