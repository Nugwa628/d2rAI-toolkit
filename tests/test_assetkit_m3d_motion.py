"""Offline animation-to-export boundary. No game, Blender, or extracted game files."""
import contextlib
import io
import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from assetkit.monster3d import motion, phases, run


def action(*values):
    points = [SimpleNamespace(co=(i, v), interpolation="LINEAR", handle_left=(i, v), handle_right=(i, v))
              for i, v in enumerate(values)]
    fc = SimpleNamespace(data_path='pose.bones["spine"].location', array_index=0, keyframe_points=points,
                         group=None, mute=False, modifiers=[])
    return SimpleNamespace(fcurves=[fc])


class Motion(unittest.TestCase):
    def write(self, path, obj):
        (self.root / path).write_text(json.dumps(obj), encoding="utf-8")
        return motion.sha(self.root / path)

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.w = run.Work(self.root)
        (self.root / "concept").mkdir()
        (self.root / "concept/look").touch()
        (self.root / run.MARKER).write_text(self.w.concept_hash())
        (self.root / "clips").mkdir()
        (self.root / "master.blend").write_bytes(b"generated")
        self.spec = {"donor": "stock", "modes": {"WL": {"clip": "walk", "from": "walk", "hd_length": 1}}}
        self.keys = motion.curves(action(0, 1, 0))
        self.transfer = {"donor": "stock", "source": "walk", "curves": self.keys,
                         "sha256": self.write("clips/stock_src.npz", ["source"])}
        self.report = {"clips": {"walk": {"transfers": {"body": self.transfer}}}}
        self.item = {"clip": "walk", "reviewer": "judge", "decision": "pass", "notes": "clean weight shift",
                     "playback": "synchronized-stock-1x-game-scale", "corrections": ["hand-keyed unmatched forelimbs"],
                     "sample": "walk.gif", "sample_sha256": self.write("walk.gif", ["playback"])}
        self.review = {"author": "artist", "modes": {"WL": self.item}}
        self.generate()

    def generate(self):
        spec = self.write("monster.json", self.spec)
        self.report["spec_sha256"] = spec
        digest = self.write("clips/report.json", self.report)
        master = motion.sha(self.root / "master.blend")
        self.state = {"clips": {"outputs": {"clips/report.json": digest, "master.blend": master}}}
        self.write("state.json", self.state)
        self.review.update(master_sha256=master, spec_sha256=spec, report_sha256=digest)
        self.write("clips/review.json", self.review)

    def check(self, live=None):
        def blender(master, script, cmd, output):
            self.assertEqual((master, script, cmd), (self.root / "master.blend", "clips_bl.py", "curves"))
            self.assertIsNotNone(live)
            output.write_text(json.dumps({"walk": live}))
        motion.check(self.root, blender)

    def test_fitted_native_body_survives_unmatched_limbs_but_replacement_fails(self):
        self.check()
        self.review["master_sha256"] = self.write("master.blend", ["hand fit"])
        self.write("clips/review.json", self.review)
        self.check({**self.keys, "forelimb": "new"})
        with self.assertRaisesRegex(ValueError, "WL: no applied"):
            self.check(motion.curves(action(0, 2, 0)))

    def test_declared_source_without_applied_keys_blocks_before_export_or_integration(self):
        self.transfer["curves"] = motion.curves(action(0, 0, 0))
        self.generate()
        with mock.patch.object(phases, "_blender") as blender, mock.patch.object(phases, "_author") as author:
            for phase in ("export", "integrate"):
                with contextlib.redirect_stderr(io.StringIO()) as log:
                    self.assertEqual(run.run(self.root, only=phase), 1)
                self.assertIn("WL: no applied native curves", log.getvalue())
            for target in ("hd", "legacy"):
                with self.assertRaisesRegex(ValueError, "WL: no applied"):
                    phases.preview_export(self.w, target)
            blender.assert_not_called()
            author.assert_not_called()

    def test_missing_and_stale(self):
        for path in ("clips/report.json", "clips/review.json", "clips/stock_src.npz", "master.blend", "walk.gif"):
            f = self.root / path
            data = f.read_bytes()
            with self.subTest(path=path):
                f.unlink()
                with self.assertRaisesRegex(ValueError, "WL:"):
                    self.check()
                f.write_bytes(b"{}")
                with self.assertRaisesRegex(ValueError, "WL:"):
                    self.check()
                f.write_bytes(data)
        self.spec["modes"]["WL"]["from"] = "run"
        self.write("monster.json", self.spec)
        with self.assertRaisesRegex(ValueError, "WL: stale native"):
            self.check()

    def add_wing(self):
        self.spec["native"] = {"chains": {"wing": "stock"}}
        wing = action(0, 2, 0)
        wing.fcurves[0].data_path = 'pose.bones["wing"].location'
        self.report["clips"]["walk"]["transfers"]["wing"] = dict(self.transfer, curves=motion.curves(wing))
        self.generate()

    def test_chain_and_hd_only_coverage(self):
        self.spec["native"] = {"chains": {"wing": "stock"}}
        self.generate()
        with self.assertRaisesRegex(ValueError, "WL: missing or stale wing"):
            self.check()
        self.add_wing()
        self.check()
        self.spec["hd_clips"] = {"dash": {"from": "walk", "hd_length": 1}}
        self.generate()
        with self.assertRaisesRegex(ValueError, "hd:dash: missing clip"):
            self.check()

    def test_wing_cannot_cover_body_and_body_exception_cannot_cover_wing(self):
        del self.spec["modes"]["WL"]["from"]
        transfers = self.report["clips"]["walk"]["transfers"]
        del transfers["body"]
        self.add_wing()
        with self.assertRaisesRegex(ValueError, "WL: no native"):
            self.check()
        with self.assertRaisesRegex(ValueError, "WL: no native"):
            phases.clips_run(self.w)
        self.allow_body_exception()
        self.check()
        with mock.patch.dict(self.item, {"exception_sha256": "stale"}):
            self.generate()
            with self.assertRaisesRegex(ValueError, "WL: stale no-donor"):
                self.check()
        transfers["wing"]["curves"] = {}
        self.generate()
        with self.assertRaisesRegex(ValueError, "WL: no applied native curves.*wing"):
            self.check()

    def test_unreviewed_self_reviewed_or_held(self):
        for key, value in (("reviewer", " Artist "), ("decision", "hold"), ("notes", ""), ("playback", "stills")):
            with self.subTest(key=key), mock.patch.dict(self.item, {key: value}):
                self.generate()
                with self.assertRaisesRegex(ValueError, "WL:"):
                    self.check()

    def allow_body_exception(self):
        exception = dict(self.item, mode="WL", author="artist", decision="allow-no-donor",
                         gap="No donor supports alternating three pairs of legs", spec_sha256=self.review["spec_sha256"],
                         sample="first.gif", sample_sha256=self.write("first.gif", ["first pass"]))
        self.item.update(exception_sha256=self.write("clips/exception-WL.json", exception))
        self.generate()
        return exception

    def test_reviewed_no_donor_only_for_this_mode_and_sample(self):
        del self.spec["modes"]["WL"]["from"]
        self.report["clips"]["walk"] = {}
        self.generate()
        with self.assertRaisesRegex(ValueError, "WL: no native"):
            phases.clips_run(self.w)
        self.item["playback"] = "1x-game-scale"
        exception = self.allow_body_exception()
        self.check()
        self.write("first.gif", ["changed"])
        with self.assertRaisesRegex(ValueError, "WL: missing or stale"):
            self.check()
        self.write("first.gif", ["first pass"])
        self.spec["modes"]["RN"] = dict(self.spec["modes"]["WL"])
        exception["spec_sha256"] = self.write("monster.json", self.spec)
        self.write("clips/exception-WL.json", exception)
        self.write("clips/exception-RN.json", exception)
        with self.assertRaisesRegex(ValueError, "RN: missing compatibility"):
            self.check()

    def test_integration_requires_matching_export_and_cache_rechecks_review(self):
        with contextlib.redirect_stderr(io.StringIO()) as log:
            self.assertEqual(run.run(self.root, only="integrate"), 1)
        self.assertIn("stale or missing reviewed export", log.getvalue())
        (self.root / "export").mkdir()
        self.write("export/export.json", {})
        self.state["export"] = {"gate": "ok", "motion": 1, "inputs": run._hashes(phases.export_inputs(self.w)),
                                "outputs": run._outputs(self.w, phases.export_outputs(self.w))}
        self.write("state.json", self.state)
        (self.root / "clips/review.json").unlink()
        for phase in ("export", "integrate"):
            with contextlib.redirect_stderr(io.StringIO()) as log:
                self.assertEqual(run.run(self.root, only=phase), 1)
            self.assertIn("WL: missing or invalid review.json", log.getvalue())
