"""testing/monster_check.py with a fake game and probe: crops per mode, the unit picked, the blz-log scan."""
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "testing"))
import monster_check as mc  # noqa: E402
from game_ctl import Image  # noqa: E402
from unit_probe import MONSTER, PLAYER  # noqa: E402


class Clock:
    def __init__(self):
        self.t = 0.0

    def __call__(self):
        return self.t

    def sleep(self, s):
        self.t += max(s, 0.05)


class FakeGame:
    def __init__(self, world):
        self.world, self.lines, self.clicks = world, [], []

    def console(self, line):
        self.lines.append(line)
        if line.startswith("cheat monster"):
            self.world["spawned"] = True
        if line == "cheat killmonster":
            self.world["killed_at"] = self.world["clock"]()
        return True

    def screenshot(self):
        return Image(64, 48, bytes(range(256)) * (64 * 48 * 3 // 256))

    def click(self, fx, fy, button="left", mods=()):
        self.clicks.append((fx, fy, mods))
        self.world["hit"] = True


class FakeProbe:
    """A unit that idles, walks, attacks, briefly sequences, is hit, then dies."""
    def __init__(self, world):
        self.w = world

    def modes(self, kind):
        if kind == PLAYER:
            return {1: (0, 1, 100, 100)}
        units = {7: (5, 1, 90, 90)}                           # an older monster nearby
        if self.w.get("spawned"):
            t = self.w["clock"]()
            mode = 1 if t < 2 else 2 if t < 4 else 4 if t < 6 else 1
            if 6 <= t < 6.2:
                mode = 14
            if self.w.get("hit") and t < 12:
                mode = 3
            k = self.w.get("killed_at")
            if k is not None:
                mode = 0 if t - k < 1 else 12
            units[42] = (77, mode, 104, 102)
        return units


class Recipe(unittest.TestCase):
    def test_crop_box_puts_the_feet_low_and_stays_inside(self):
        self.assertEqual(mc.crop_box(0.5, 0.5, (1920, 1080), (400, 400)), (760, 280, 1160, 680))
        l, t, r, b = mc.crop_box(0.0, 0.99, (1920, 1080), (400, 400))
        self.assertEqual((l, b), (0, 1080))

    def test_pick_is_the_new_unit_nearest_the_player(self):
        before = {7: (5, 1, 90, 90)}
        after = {7: (5, 1, 90, 90), 8: (77, 1, 130, 130), 9: (78, 1, 102, 101)}
        self.assertEqual(mc.pick_unit(before, after, (100, 100)), 9)
        self.assertIsNone(mc.pick_unit(after, after, (100, 100)))

    def test_pass_captures_each_mode_once(self):
        c = Clock()
        world = {"clock": c}
        g, p = FakeGame(world), FakeProbe(world)
        with tempfile.TemporaryDirectory() as td:
            rep = mc.Pass(g, p, Path(td) / "hd", ["NU", "WL", "A1", "SQ", "GH", "DT", "DD", "S1"], "cheat monster x", 20,
                          (32, 24), clock=c, sleep=c.sleep, log=lambda *_: None).run()
            for m in ("NU", "WL", "A1", "SQ", "GH", "DT", "DD"):
                self.assertIn(m, rep["captured"], rep)
                f = Path(td) / "hd" / rep["captured"][m]["crop"]
                self.assertEqual(mc.sha(f), rep["captured"][m]["sha256"])
                self.assertTrue((Path(td) / "hd" / ("%s_full.png" % m)).exists())
            self.assertNotIn("S1.png", {f.name for f in (Path(td) / "hd").iterdir()})
            self.assertEqual(rep["missing"], ["S1"])               # reported, not a failure
        self.assertIn("cheat killmonster", g.lines)
        self.assertTrue(g.clicks and g.clicks[0][2] == ("shift",))

    def test_wanted_modes_are_every_listed_mode(self):
        self.assertEqual(mc.wanted_modes({"NU": {}, "bl": {}, "DT": {}, "zz": {}, "A1": {}}), ["NU", "A1", "BL", "DT", "ZZ"])

    def test_crop_size(self):
        img = Image(10, 8, bytes(range(240)))
        c = mc.crop(img, (2, 1, 6, 4))
        self.assertEqual((c.width, c.height), (4, 3))
        self.assertEqual(c.rgb[:3], img.rgb[(1 * 10 + 2) * 3:(1 * 10 + 2) * 3 + 3])

    def test_blz_log_lines(self):
        with tempfile.TemporaryDirectory() as td:
            (Path(td) / "blz-log.txt").write_text("ok\nmissing hd/character/enemy/mod_leoric/x.texture\nother\n")
            self.assertEqual(mc.log_lines(td, "mod_leoric"), ["missing hd/character/enemy/mod_leoric/x.texture"])
            self.assertEqual(mc.log_lines(Path(td) / "none", "x"), [])


if __name__ == "__main__":
    unittest.main()
