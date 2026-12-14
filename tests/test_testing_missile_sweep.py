"""Tests for testing/missile_sweep.py: synthetic frames and trials, no game."""
from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "testing"))

import game_ctl  # noqa: E402
import missile_sweep as ms  # noqa: E402
import unit_probe as up  # noqa: E402

W, H = 400, 300


def frame(spots=(), bars=False, base=40):
    """A flat grey frame with bright squares (x, y, size) and, for the legacy view, black side bars."""
    px = bytearray([base] * (W * H * 3))
    for x, y, n in spots:
        for yy in range(y, y + n):
            px[(yy * W + x) * 3:(yy * W + x + n) * 3] = bytes([250]) * (n * 3)
    if bars:
        for yy in range(H):
            px[yy * W * 3:(yy * W + int(W * 0.12)) * 3] = bytes(int(W * 0.12) * 3)
    return game_ctl.Image(W, H, bytes(px))


def grids(frames):
    return [ms.grid(f) for f in frames]


def trial(drawn, created=True, seen=True, dirty=False):
    return {"drawn": drawn, "created": created, "seen": seen, "dirty": dirty}


class Frames(unittest.TestCase):
    def setUp(self):
        try:
            import numpy  # noqa: F401  (the detector's, as assetkit's)
        except ImportError:
            self.skipTest("needs numpy")

    def test_missile_drawn_in_two_frames(self):
        base = grids([frame()] * 4)
        posts = grids([frame([(300, 100, 20)]), frame([(320, 100, 20)])])
        r = ms.judge(base, posts)
        self.assertTrue(r["drawn"])
        self.assertEqual(r["hits"], 2)

    def test_one_frame_blip_is_not_drawn(self):
        r = ms.judge(grids([frame()] * 4), grids([frame([(300, 100, 20)]), frame(), frame()]))
        self.assertIs(r["drawn"], False)

    def test_baseline_motion_is_masked(self):
        flicker = [frame([(300, 100, 20)]), frame(), frame([(300, 100, 20)]), frame()]
        r = ms.judge(grids(flicker), grids([frame([(300, 100, 20)])] * 3))
        self.assertIs(r["drawn"], False)  # the same spot that already flickered

    def test_player_box_never_judged(self):
        f = frame()
        fixed = ms.player_cells(f)
        self.assertTrue(fixed.any())
        l, t, _, _ = f.box(*ms.PLAYER)
        spot = [(l + 2, t + 2, 16)]
        r = ms.judge(grids([f] * 4), grids([frame(spot)] * 3), fixed)
        self.assertIs(r["drawn"], False)

    def test_noisy_baseline_is_none(self):
        noisy = [frame([(x, y, 30) for x in range(170, 380, 40) for y in range(70, 190, 40)]), frame()] * 2
        r = ms.judge(grids(noisy), grids([frame()] * 3))
        self.assertIsNone(r["drawn"])

    def test_legacy_view(self):
        self.assertTrue(ms.is_legacy(frame(bars=True)))
        self.assertFalse(ms.is_legacy(frame()))

    def test_dilate_stays_in_grid(self):
        import numpy as np
        m = np.zeros((4, 4), bool)
        m[0, 0] = True
        self.assertEqual(int(ms.dilate(m, 1).sum()), 4)


class Classify(unittest.TestCase):
    def test_statuses(self):
        self.assertEqual(ms.classify([trial(True)], [trial(True)])[0], "visible")
        self.assertEqual(ms.classify([trial(False), trial(False)], [trial(True)])[0], "missing-hd")
        self.assertEqual(ms.classify([trial(False)], [trial(False)])[0], "no-legacy")
        self.assertEqual(ms.classify([trial(None)], [trial(True)])[0], "inconclusive")

    def test_never_missing_without_a_client_missile(self):
        self.assertEqual(ms.classify([trial(False, seen=False)], [trial(True, seen=False)])[0], "inconclusive")
        self.assertEqual(ms.classify([trial(False, created=False)], [trial(True, created=False)])[0], "inconclusive")

    def test_leftover_missile_never_decides(self):
        self.assertEqual(ms.classify([trial(True, dirty=True)], [trial(True)])[0], "inconclusive")
        self.assertEqual(ms.classify([trial(False)], [trial(True, dirty=True)])[0], "inconclusive")

    def test_crash(self):
        status, reason = ms.classify([{"crash": True}], [])
        self.assertEqual(status, "inconclusive")
        self.assertIn("crash", reason)


class Scope(unittest.TestCase):
    def test_rows_with_art_and_their_skill(self):
        try:
            import numpy  # noqa: F401  (assetkit's own dependency)
        except ImportError:
            self.skipTest("assetkit needs numpy")
        with tempfile.TemporaryDirectory() as d:
            Path(d, "missiles.txt").write_text("Missile\tCelFile\tSkill\nfirebolt\tFirebolt\t\nghost\t\t\n"
                                               "zharbolts\tZharBolt\tZharBarrage\n", encoding="utf-8")
            Path(d, "skills.txt").write_text("skill\tsrvmissilea\nAttack\t\nZharBarrage\tzharbolts\n", encoding="utf-8")
            items = ms.scope(d)
            self.assertEqual([(i["row"], i["missile"], i["skill"]) for i in items], [(0, "firebolt", 0), (2, "zharbolts", 1)])
            self.assertEqual([i["row"] for i in ms.scope(d, rows=[1])], [1])


class ProbeLayout(unittest.TestCase):
    def test_loader140_uses_93847_tables(self):
        a, b = up.DEFAULT_LAYOUT, up.LOADER140_LAYOUT
        self.assertEqual(b.image_stamp, 0x69a774a9)
        self.assertEqual((a.client_units, a.client_missiles, a.unit_fields, a.unit_next),
                         (b.client_units, b.client_missiles, b.unit_fields, b.unit_next))
        self.assertEqual(set(up.LAYOUTS), {0x6ab3782c, 0x69a774a9})


if __name__ == "__main__":
    unittest.main()
