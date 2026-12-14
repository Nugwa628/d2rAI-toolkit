"""The monster-author runner (assetkit.monster3d.run): skip, re-run, approval, gate stop, retry cap, spec from tables."""
import json
import os
import tempfile
import unittest
from pathlib import Path

try:
    import numpy, PIL  # noqa: E401,F401
except ImportError as _e:
    raise unittest.SkipTest("assetkit needs numpy and Pillow: %s" % _e)

from assetkit.formats import cof
from assetkit.monster3d import run
from PIL import Image

CALLS = []


def phase(name, gate=None, owner=None, src="in.txt"):
    def go(w):
        CALLS.append(name)
        (w.dir / (name + ".out")).write_text(str(len(CALLS)))
        return [name + ".out"]
    return run.Phase(name, lambda w: [w.dir / src], go, gate or (lambda w: None), owner)


class Runner(unittest.TestCase):
    def setUp(self):
        CALLS.clear()
        self.t = tempfile.TemporaryDirectory()
        self.w = Path(self.t.name)
        (self.w / "concept").mkdir()
        (self.w / "concept" / "front.png").write_bytes(b"sheet1")
        for n in ("hold.png", "readability.png"):            # the approval covers hold and readability (#562)
            Image.new("RGB", (1, 1)).save(self.w / "concept" / n)   # and they must open as images (#579)
        (self.w / "in.txt").write_text("a")
        self.saved = run.PHASES[:]
        run.PHASES[:] = [run.Phase("concept", lambda w: w.sheets(), lambda w: [], lambda w: w.approval(), None, False),
                         phase("one"), phase("two")]

    def tearDown(self):
        run.PHASES[:] = self.saved
        self.t.cleanup()

    def test_refuses_until_approved_then_skips_then_reruns(self):
        self.assertEqual(run.run(self.w), 1)
        self.assertEqual(CALLS, [])
        run.approve(self.w)
        self.assertEqual(run.run(self.w), 0)
        self.assertEqual(CALLS, ["one", "two"])
        run.run(self.w)
        self.assertEqual(CALLS, ["one", "two"])               # same hashes: skipped
        (self.w / "in.txt").write_text("b")
        run.run(self.w)
        self.assertEqual(CALLS, ["one", "two", "one", "two"])  # changed input: re-run

    def test_phases_get_an_absolute_work_dir(self):
        seen = []
        run.PHASES.append(run.Phase("abs", lambda w: [], lambda w: seen.append(w.dir) or [], lambda w: None, None))
        run.approve(self.w)
        cwd = os.getcwd()
        os.chdir(self.w)
        try:
            run.run(Path("."))
        finally:
            os.chdir(cwd)
        self.assertTrue(seen and seen[0].is_absolute())

    def test_changed_concept_invalidates_approval(self):
        run.approve(self.w)
        (self.w / "concept" / "front.png").write_bytes(b"sheet2")
        self.assertEqual(run.run(self.w), 1)
        self.assertEqual(CALLS, [])

    def test_only_and_from(self):
        run.approve(self.w)
        run.run(self.w, only="two")
        self.assertEqual(CALLS, ["two"])
        run.run(self.w, start="one")
        self.assertEqual(CALLS, ["two", "one"])

    def test_gate_failure_stops_and_retry_is_capped(self):
        run.approve(self.w)
        run.PHASES[2] = phase("two", gate=lambda w: "iou 0.4 < 0.8", owner="one")
        self.assertEqual(run.run(self.w), 1)
        self.assertEqual(CALLS.count("two"), 1)               # no reroll by default: the artist asks for one
        self.assertEqual(CALLS.count("one"), 1)
        self.assertEqual(json.loads((self.w / "state.json").read_text())["two"]["gate"], "iou 0.4 < 0.8")
        CALLS.clear()
        (self.w / "author.json").write_text('{"max_rounds": 1}')
        run.run(self.w)
        self.assertEqual(CALLS.count("two"), 2)


class Spec(unittest.TestCase):
    def test_spec_from_tables_and_cofs(self):
        with tempfile.TemporaryDirectory() as t:
            d = Path(t) / "files/data/global"
            (d / "excel").mkdir(parents=True)
            (d / "monsters/zz/cof").mkdir(parents=True)
            (d / "excel/monstats.txt").write_text("Id\tMonStatsEx\tCode\nFoo\tfoo\tzz\n")
            (d / "excel/monstats2.txt").write_text("Id\tBaseW\tmNU\tmA1\tmSQ\tmWL\nfoo\thth\t1\t1\t1\t\n")
            for mode, fr, sp, ev in (("nu", 4, 128, {}), ("a1", 6, 200, {3: 1})):
                (d / "monsters/zz/cof" / ("zz%shth.cof" % mode)).write_bytes(
                    cof.write_cof(fr, 8, sp, (-1, 1, -2, 0), [("tr", "hth")], ev))
            brief = {"name": "foo", "donor": "dn", "size": "0.5", "project": t}
            s = run.build_spec(brief)
            self.assertEqual(s["modes"], {"NU": {"clip": "neutral", "frames": 4, "speed": 128},
                                          "A1": {"clip": "attack1", "frames": 6, "speed": 200, "events": {"3": 1}}})
            self.assertEqual((s["token"], s["donor"], s["scale"]), ("zz", "dn", 0.5))
            self.assertNotIn("rig_ignore", s)
            self.assertEqual(run.build_spec({**brief, "rig_ignore": "spirit, bendy"})["rig_ignore"], ["spirit", "bendy"])
            (d / "excel/monstats2.txt").write_text("Id\tBaseW\tmNU\tmWL\nfoo\thth\t1\t1\n")
            with self.assertRaises(SystemExit):                # WL is on but has no COF: never invented
                run.build_spec(brief)

    def _seq_project(self, t, seq_rows):
        d = Path(t) / "files/data/global"
        (d / "excel").mkdir(parents=True)
        (d / "monsters/zz/cof").mkdir(parents=True)
        (d / "excel/monstats.txt").write_text("Id\tMonStatsEx\tCode\tSk1mode\nFoo\tfoo\tzz\tseq_x\n")
        (d / "excel/monstats2.txt").write_text("Id\tBaseW\tmNU\tmA1\tmWL\nfoo\thth\t1\t1\t\n")
        (d / "excel/monseq.txt").write_text("sequence\tmode\tframe\tdir\tevent\n" + seq_rows)
        for mode, fr in (("nu", 4), ("a1", 6), ("wl", 8)):
            (d / "monsters/zz/cof" / ("zz%shth.cof" % mode)).write_bytes(
                cof.write_cof(fr, 8, 128, (-1, 1, -2, 0), [("tr", "hth")]))
        return {"name": "foo", "donor": "dn", "size": "1", "project": t}

    def test_monseq_mode_is_required_and_frames_checked(self):
        with tempfile.TemporaryDirectory() as t:
            brief = self._seq_project(t, "seq_x\tWL\t7\t\t\nseq_x\tA1\t5\t\t\nseq_y\tWL\t99\t\t\n")
            self.assertEqual(sorted(run.build_spec(brief)["modes"]), ["A1", "NU", "WL"])   # WL only via the sequence
            (Path(t) / "files/data/global/excel/monseq.txt").write_text("sequence\tmode\tframe\nseq_x\tWL\t8\n")
            with self.assertRaises(SystemExit):                # frame 8 of an 8-frame clip
                run.build_spec(brief)

    def test_monseq_file_is_a_spec_input(self):
        with tempfile.TemporaryDirectory() as t:
            brief = self._seq_project(t, "seq_x\tWL\t1\t\t\n")
            self.assertIn(Path(t) / "files/data/global/excel/monseq.txt", run.load_spec(brief)[1])

    def test_sequence_only_mode_error_and_missing_sequence(self):
        with tempfile.TemporaryDirectory() as t:
            brief = self._seq_project(t, "seq_x\tWL\t1\t\t\n")
            (Path(t) / "files/data/global/monsters/zz/cof/zzwlhth.cof").unlink()
            with self.assertRaises(SystemExit) as e:
                run.build_spec(brief)
            self.assertIn("monseq sequence", str(e.exception))
            (Path(t) / "files/data/global/excel/monseq.txt").write_text("sequence\tmode\tframe\nseq_other\tA1\t1\n")
            with self.assertRaises(SystemExit) as e:
                run.build_spec(brief)
            self.assertIn("seq_x", str(e.exception))

    def test_every_mode_token_has_a_slot(self):
        tokens = {"NU", "WL", "RN", "GH", "A1", "A2", "BL", "SC", "S1", "S2", "S3", "S4", "DT", "DD", "KB", "SQ"}
        self.assertEqual(tokens - set(run.CLIPS) - set(run.ALIAS_MODES), set())
        self.assertEqual((run.CLIPS["SC"], run.CLIPS["BL"]), ("cast", "block"))

    def test_extra_roots_come_after_project_before_game(self):
        with tempfile.TemporaryDirectory() as t:
            t = Path(t)
            d = t / "p/files/data/global"
            (d / "excel").mkdir(parents=True)
            (d / "excel/monstats.txt").write_text("Id\tMonStatsEx\tCode\nFoo\tfoo\tzz\n")
            (d / "excel/monstats2.txt").write_text("Id\tBaseW\tmNU\tmSC\nfoo\thth\t1\t1\n")
            def put(root, mode, fr):
                f = t / root / "global/monsters/zz/cof" / ("zz%shth.cof" % mode)
                f.parent.mkdir(parents=True, exist_ok=True)
                f.write_bytes(cof.write_cof(fr, 8, 128, (-1, 1, -2, 0), [("tr", "hth")]))
            put("p/files/data", "nu", 1)
            for r, n in (("x1", 2), ("x2", 3)):
                put(r, "nu", n)
                put(r, "sc", n)
            brief = {"name": "foo", "donor": "dn", "size": "1", "project": str(t / "p")}
            s = run.build_spec(brief, [t / "x1", t / "x2"])
            self.assertEqual((s["modes"]["NU"]["frames"], s["modes"]["SC"]["frames"], s["modes"]["SC"]["clip"]), (1, 2, "cast"))

    def test_cof_edit_reruns_spec_and_bad_owner_refused(self):
        with tempfile.TemporaryDirectory() as t:
            d = Path(t) / "proj/files/data/global"
            (d / "excel").mkdir(parents=True)
            (d / "monsters/zz/cof").mkdir(parents=True)
            (d / "excel/monstats.txt").write_text("Id\tMonStatsEx\tCode\nFoo\tfoo\tzz\n")
            (d / "excel/monstats2.txt").write_text("Id\tBaseW\tmNU\nfoo\thth\t1\n")
            f = d / "monsters/zz/cof/zznuhth.cof"
            wr = lambda n: f.write_bytes(cof.write_cof(n, 8, 128, (-1, 1, -2, 0), [("tr", "hth")]))
            wr(4)
            w = Path(t) / "w"
            w.mkdir()
            (w / "brief.md").write_text("name: foo\ndonor: dn\nsize: 1\nproject: %s\ncanvas: 10,20\n" % (Path(t) / "proj").as_posix())
            saved = run.PHASES[:]
            run.PHASES[:] = [saved[0]]
            try:
                self.assertEqual(run.run(w), 0)
                m = json.loads((w / "monster.json").read_text())
                self.assertEqual((m["modes"]["NU"]["frames"], m["legacy"]["canvas"], "anchor" in m["legacy"]), (4, [10, 20], False))
                wr(9)
                self.assertEqual(run.run(w), 0)
                self.assertEqual(json.loads((w / "monster.json").read_text())["modes"]["NU"]["frames"], 9)
                run.PHASES[:] = [run.Phase("a", lambda w: [], lambda w: [], owner="a")]
                with self.assertRaises(SystemExit):
                    run.check_phases()
            finally:
                run.PHASES[:] = saved




class ApproveSheets(unittest.TestCase):
    """#562: the approval covers the hold pose and the readability sheet."""
    def setUp(self):
        self.t = tempfile.TemporaryDirectory()
        self.w = Path(self.t.name)
        (self.w / "concept").mkdir()
        (self.w / "concept" / "front.png").write_bytes(b"f")

    def tearDown(self):
        self.t.cleanup()

    def png(self, name):
        Image.new("RGB", (4, 4)).save(self.w / "concept" / name)

    def test_refuses_without_hold_and_readability(self):
        with self.assertRaises(SystemExit) as e:
            run.approve(self.w)
        self.assertIn("hold or readability", str(e.exception))
        self.assertFalse((self.w / run.MARKER).exists())
        self.png("hold.png")
        with self.assertRaises(SystemExit) as e:
            run.approve(self.w)
        self.assertIn("readability", str(e.exception))
        self.png("readability.png")
        run.approve(self.w)
        self.assertIsNone(run.Work(self.w).approval())

    def test_holds_nothing_needs_only_readability(self):
        (self.w / "brief.md").write_text("name: x\nholds: nothing\n")
        self.png("readability.png")
        run.approve(self.w)
        self.assertIsNone(run.Work(self.w).approval())

    def test_provenance_sidecars_are_not_the_images(self):
        (self.w / "concept" / "hold.png.json").write_text("{}")
        (self.w / "concept" / "readability.png.json").write_text("{}")
        with self.assertRaises(SystemExit) as e:
            run.approve(self.w)
        self.assertIn("hold or readability", str(e.exception))
        self.assertFalse((self.w / run.MARKER).exists())

    def test_holds_nothing_still_needs_readability(self):
        (self.w / "brief.md").write_text("name: x\nholds: nothing\n")
        with self.assertRaises(SystemExit) as e:
            run.approve(self.w)
        self.assertIn("readability", str(e.exception))
        self.assertNotIn("hold or", str(e.exception))

    def test_refuses_a_required_sheet_that_is_not_an_image(self):  # #579
        self.png("hold.png")
        self.png("readability.png")
        good = (self.w / "concept" / "readability.png").read_bytes()
        for name, data in (("readability.png", b""), ("readability.png", b"not a png"), ("hold.png", good[:40]),
                           ("hold.png", good[:-12] + b"\0" * 12)):
            with self.subTest(name=name, size=len(data)):
                self.png("hold.png")
                self.png("readability.png")
                (self.w / "concept" / name).write_bytes(data)
                with self.assertRaises(SystemExit) as e:
                    run.approve(self.w)
                self.assertIn(name, str(e.exception))
                self.assertIn("not a readable image", str(e.exception))
                self.assertFalse((self.w / run.MARKER).exists())
        self.png("hold.png")
        (self.w / "concept" / "hold.png").unlink()
        Image.effect_noise((64, 64), 40).convert("RGB").save(self.w / "concept" / "hold.jpg")
        jpg = (self.w / "concept" / "hold.jpg").read_bytes()
        (self.w / "concept" / "hold.jpg").write_bytes(jpg[:-10])   # verify() alone accepts this one
        with self.assertRaises(SystemExit) as e:
            run.approve(self.w)
        self.assertIn("hold.jpg", str(e.exception))
        self.assertFalse((self.w / run.MARKER).exists())
        (self.w / "concept" / "hold.jpg").write_bytes(jpg)
        run.approve(self.w)   # front.png is not a required sheet: only hold and readability are opened
        self.assertIsNone(run.Work(self.w).approval())

    def test_new_sheets_are_in_the_hash(self):
        self.png("hold.png")
        self.png("readability.png")
        (self.w / "concept" / "pose_a1.png").write_bytes(b"pose")
        run.approve(self.w)
        (self.w / "concept" / "pose_a1.png").write_bytes(b"changed")
        self.assertIsNotNone(run.Work(self.w).approval())


if __name__ == "__main__":
    unittest.main()
