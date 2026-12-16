"""Game-free checks on the native author JSON structures."""
import unittest

from assetkit.monster3d import hd_walk as hd


class Cadence(unittest.TestCase):
    def setUp(self):
        self.config = dict(duration=1, period=.8, Velocity=10, Run=15)
        self.walk = dict(animationName="Walk", validForWalk=True, validForRun=True, baseMoveSpeed=6)
        self.run = dict(self.walk, animationName="walk2", validForWalk=False)
        self.unit = {"entities": [{"components": [
            {"type": "MoveAnimationSelectComponent", "animationOptions": [self.walk, self.run]}]}]}

    def test_shared_and_separate_options(self):
        with self.assertWarnsRegex(UserWarning, "classic WL"):
            result = hd.configure_walk(self.unit, self.config, .4)
        self.assertEqual(self.walk["baseMoveSpeed"], 8)
        self.assertEqual(self.run["baseMoveSpeed"], 12)
        self.assertAlmostEqual(result["shared_run_period"], 8 / 15)
        hd.configure_walk(self.unit, self.config, None, check=True)
        self.walk["baseMoveSpeed"] = 6
        with self.assertRaisesRegex(ValueError, "baseMoveSpeed"):
            hd.configure_walk(self.unit, self.config, None, check=True)

    def test_classic_unchanged(self):
        mode = dict(frames=8, speed=200, clip="walk")
        spec = hd.with_duration({"hd_walk": self.config, "modes": {"WL": mode.copy()}})
        self.assertEqual(spec["modes"]["WL"], dict(mode, hd_length=1))

    def test_bad_config(self):
        for key, value in (("Velocity", 0), ("Run", float("nan")), ("duration", float("nan")), ("period", 0)):
            with self.assertRaises(ValueError):
                hd.configure_walk(self.unit, dict(self.config, **{key: value}), 1)
        with self.assertRaisesRegex(ValueError, "missing"):
            hd.configure_walk({"entities": []}, self.config, 1)

    def test_explicit_speed_and_canonical_fields(self):
        options = dict(duration=1, velocity=10, run=15, base_move_speed=8)
        hd.configure_walk(self.unit, options, 1)
        self.assertEqual(self.walk["baseMoveSpeed"], 8)
        with self.assertRaisesRegex(ValueError, "disagrees"):
            hd.configure_walk(self.unit, dict(options, target_period=2), 1)
        del options["base_move_speed"]
        hd.configure_walk(self.unit, dict(options, target_period=.8), 1)
        self.assertEqual(self.run["baseMoveSpeed"], 12)

    def test_brief_reads_gameplay_speeds_without_editing_tables(self):
        import tempfile
        from pathlib import Path
        try:
            from assetkit.formats import cof
            from assetkit.monster3d import run
        except ImportError as e:
            self.skipTest(str(e))
        with tempfile.TemporaryDirectory() as t:
            d = Path(t) / "files/data/global"
            (d / "excel").mkdir(parents=True)
            (d / "monsters/zz/cof").mkdir(parents=True)
            table = d / "excel/monstats.txt"
            rows = "Id\tCode\tVelocity\tRun\nfoo\tzz\t8\t12\n"
            table.write_text(rows)
            (d / "excel/monstats2.txt").write_text("Id\tBaseW\tmWL\nfoo\thth\t1\n")
            (d / "monsters/zz/cof/zzwlhth.cof").write_bytes(
                cof.write_cof(8, 8, 200, (-1, 1, -2, 0), [("tr", "hth")], {}))
            spec = run.build_spec(dict(name="foo", donor="dn", size="1", project=t,
                                       hd_walk='{"duration":1,"target_period":0.9}', vfx="[]"))
            self.assertEqual(spec["hd_walk"], dict(velocity=8, run=12, duration=1, target_period=.9))
            self.assertEqual(spec["modes"]["WL"]["hd_length"], 1)
            self.assertEqual(spec["vfx"], [])
            self.assertEqual(table.read_text(), rows)
            table.write_text(rows.replace("\t12\n", "\t0\n"))
            spec = run.build_spec(dict(name="foo", donor="dn", size="1", project=t,
                                       hd_walk='{"duration":1,"target_period":0.9}'))
            self.assertEqual(spec["hd_walk"]["run"], 8)

    def test_missing_run_speed_uses_velocity(self):
        for value in ("0", 0, "", None, -1):
            with self.subTest(value=value):
                result = hd.configure_walk(self.unit, dict(self.config, Run=value), 1)
                self.assertEqual(self.run["baseMoveSpeed"], self.walk["baseMoveSpeed"])
                self.assertAlmostEqual(result["shared_run_period"], .8)
