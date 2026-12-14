"""The runner's wired phases (assetkit.monster3d.phases): order, inputs, skip on unchanged inputs, retry owners, failures
naming the phase, integrate's project writes, and the brief's byte-order mark. No Blender or generator runs here."""
import contextlib
import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

try:
    import numpy, PIL, scipy  # noqa: E401,F401
except ImportError as _e:
    raise unittest.SkipTest("assetkit needs numpy, Pillow and scipy: %s" % _e)

from assetkit.monster3d import gen, phases, run
from PIL import Image


class Wiring(unittest.TestCase):
    def test_order_and_no_stub_left(self):
        by = {p.name: p for p in run.PHASES}
        self.assertEqual(list(by), ["spec", "concept", "image3d", "refine", "rig", "texture", "clips", "export", "qa",
                                    "integrate"])
        for n in ("image3d", "rig", "texture", "clips", "export", "integrate"):
            self.assertEqual(getattr(by[n].run, "__module__", ""), "assetkit.monster3d.phases", n)
        self.assertEqual((by["refine"].owner, by["export"].owner), ("image3d", "clips"))   # gate failures retry these
        self.assertEqual((by["rig"].owner, by["texture"].owner), (None, None))     # these gates stop
        run.check_phases()

    def test_image3d_inputs_hold_the_provider_settings(self):
        with tempfile.TemporaryDirectory() as t:
            w = run.Work(Path(t))
            (w.dir / "image3d.json").write_text('{"meshes": []}')
            with mock.patch.object(gen, "settings", return_value={"mesh": "triposg", "triposg_repo": "a", "codex_timeout": 1, "image": "x"}):
                phases.image3d_inputs(w)
                a = run.sha(w.dir / "image3d.gen.json")
            with mock.patch.object(gen, "settings", return_value={"mesh": "triposg", "triposg_repo": "b", "codex_timeout": 2}):
                phases.image3d_inputs(w)
                b = run.sha(w.dir / "image3d.gen.json")
            self.assertNotEqual(a, b)
            self.assertNotIn("codex_timeout", (w.dir / "image3d.gen.json").read_text())
            self.assertNotIn('"image"', (w.dir / "image3d.gen.json").read_text())

    def test_retry_round_changes_the_seed_and_is_recorded(self):
        with tempfile.TemporaryDirectory() as t:
            w = run.Work(Path(t))
            (w.dir / "in.png").write_bytes(b"a")
            (w.dir / "image3d.json").write_text('{"meshes": [{"image": "in.png", "out": "image3d/b.glb", "seed": 5}]}')
            seen = []
            for rnd in (0, 2):
                w.round = rnd
                if rnd:
                    (w.dir / "image3d").mkdir(exist_ok=True)
                    (w.dir / "image3d/seeds.json").write_text('{"image3d/b.glb": 5}')
                with mock.patch.object(gen, "generate_mesh", lambda src, seed, q, out: seen.append(seed)):
                    outs = phases.image3d_run(w)
                self.assertEqual(json.loads((w.dir / "image3d/seeds.json").read_text()), {"image3d/b.glb": seen[-1]})
            self.assertEqual(seen, [5, 6])    # a retry: last recorded seed + 1
            self.assertIn("image3d/seeds.json", outs)

    def test_inputs_are_the_files_read(self):
        with tempfile.TemporaryDirectory() as t:
            w = run.Work(Path(t))
            (w.dir / "image3d.json").write_text('{"meshes": [{"image": "c/front.png", "out": "image3d/body.glb"}]}')
            (w.dir / "texture.json").write_text('{"views": [{"name": "f", "file": "concept/f.png", "dir": "front"}]}')
            rel = lambda fs: {Path(f).relative_to(w.dir).as_posix() for f in fs}  # noqa: E731
            self.assertEqual(rel(phases.image3d_inputs(w)), {"image3d.json", "image3d.gen.json", "c/front.png"})
            self.assertEqual(rel(phases.rig_inputs(w)), {"monster.json", "mesh.npz"})
            self.assertEqual(rel(phases.texture_inputs(w)), {"texture.json", "concept/f.png", "rig/fit.blend", "refine/body.npz"})
            self.assertIn("texture/master.blend", rel(phases.clips_inputs(w)))
            self.assertEqual(rel(phases.export_inputs(w)), {"monster.json", "master.blend"})
            (w.dir / "texture").mkdir()
            (w.dir / "texture/albedo.png").write_bytes(b"png")
            self.assertIn("texture/albedo.png", rel(phases.export_inputs(w)))   # a repaint re-runs the export


class Runs(unittest.TestCase):
    def setUp(self):
        self.t = tempfile.TemporaryDirectory()
        self.w = Path(self.t.name)
        (self.w / "concept").mkdir()
        (self.w / "concept" / "front.png").write_bytes(b"sheet")
        for n in ("hold.png", "readability.png"):            # the approval covers hold and readability (#562)
            Image.new("RGB", (1, 1)).save(self.w / "concept" / n)   # and they must open as images (#579)
        run.approve(self.w)
        self.saved = run.PHASES[:]
        by = {p.name: p for p in run.PHASES}
        run.PHASES[:] = [by["concept"], by["image3d"]]
        (self.w / "image3d.json").write_text('{"meshes": [{"image": "in.png", "out": "image3d/body.glb", "seed": 5}]}')
        (self.w / "in.png").write_bytes(b"a")
        self.calls = []

    def tearDown(self):
        run.PHASES[:] = self.saved
        self.t.cleanup()

    def fake_mesh(self, src, seed, quality, out):
        self.calls.append((Path(src).name, seed, quality))
        Path(out).parent.mkdir(parents=True, exist_ok=True)
        Path(out).write_bytes(b"glb%d" % len(self.calls))
        return Path(out)

    def test_refine_retry_gives_image3d_a_new_seed(self):     # #514: the runner sets the round, not the test
        fails = [True]

        def gate(w):
            bad, fails[0] = fails[0], False
            return "mesh too big" if bad else None
        (self.w / "author.json").write_text('{"max_rounds": 3}')   # rerolls only when the artist asks
        run.PHASES.append(run.Phase("refine", lambda w: [], lambda w: [], gate, "image3d"))
        with mock.patch.object(gen, "generate_mesh", self.fake_mesh):
            self.assertEqual(run.run(self.w), 0)
        self.assertEqual([c[1] for c in self.calls], [5, 6])

    def test_two_gates_retrying_image3d_never_repeat_a_seed(self):
        fails = {"refine": True, "later": True}

        def gate(n):
            def g(w):
                bad, fails[n] = fails[n], False
                return "bad" if bad else None
            return g
        (self.w / "author.json").write_text('{"max_rounds": 3}')   # rerolls only when the artist asks
        run.PHASES += [run.Phase("refine", lambda w: [], lambda w: [], gate("refine"), "image3d"),
                       run.Phase("later", lambda w: [], lambda w: [], gate("later"), "image3d")]
        with mock.patch.object(gen, "generate_mesh", self.fake_mesh):
            self.assertEqual(run.run(self.w), 0)
        self.assertEqual([c[1] for c in self.calls], [5, 6, 7])

    def test_skip_on_unchanged_inputs_rerun_on_change(self):
        with mock.patch.object(gen, "generate_mesh", self.fake_mesh), contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(run.run(self.w), 0)
            self.assertEqual(run.run(self.w), 0)
            self.assertEqual(self.calls, [("in.png", 5, "high")])         # second run skipped
            (self.w / "in.png").write_bytes(b"b")
            run.run(self.w)
        self.assertEqual(len(self.calls), 2)
        st = json.loads((self.w / "state.json").read_text())
        self.assertEqual(list(st["image3d"]["outputs"]), ["image3d/body.glb", "image3d/seeds.json", "image3d/provenance.json"])

    def test_tool_failure_stops_naming_the_phase(self):
        def boom(*a):
            raise RuntimeError("triposg failed (exit 1)")
        err = io.StringIO()
        with mock.patch.object(gen, "generate_mesh", boom), contextlib.redirect_stderr(err), \
                contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(run.run(self.w), 1)
        self.assertIn("STOP image3d: RuntimeError: triposg failed", err.getvalue())


    def test_clip_failure_keeps_subprocess_diagnostic(self):
        run.PHASES[:] = self.saved
        (self.w / "texture").mkdir()
        (self.w / "texture/master.blend").touch()
        (self.w / "clips").mkdir()
        (self.w / "clips/donor_src.npz").touch()
        (self.w / "monster.json").write_text(json.dumps({"donor": "donor", "native": {
            "chains": {"wing": "donor"}, "chain_clips": {"wing": {"dash": "missing"}}}}))
        progress = "clip progress\n" * 200
        diagnostic = "native.chain_clips: wing clip dash requests 'missing', which donor donor lacks"

        for stdout, stderr, expected in ((progress, diagnostic, diagnostic), (progress + "tool failed", "", "tool failed")):
            with self.subTest(expected=expected):
                result = mock.Mock(returncode=1, stdout=stdout, stderr=stderr)
                log = io.StringIO()
                with mock.patch.object(phases.subprocess, "run", return_value=result), \
                        contextlib.redirect_stderr(log), contextlib.redirect_stdout(io.StringIO()):
                    self.assertEqual(run.run(self.w, only="clips"), 1)
                self.assertIn("STOP clips: RuntimeError:", log.getvalue())
                self.assertIn(expected, log.getvalue())


class Gates(unittest.TestCase):
    def test_rig_and_texture_gates_read_the_tool_reports(self):
        with tempfile.TemporaryDirectory() as t:
            w = run.Work(Path(t))
            (w.dir / "rig").mkdir()
            (w.dir / "rig" / "gate.json").write_text('{"pass": false, "joints_outside": ["neck"]}')
            self.assertIn("joints_outside ['neck']", phases.rig_gate(w))
            (w.dir / "rig" / "gate.json").write_text('{"pass": true}')
            self.assertIsNone(phases.rig_gate(w))
            (w.dir / "texture").mkdir()
            rep = {"views": [{"view": "front", "used": True}, {"view": "back", "used": False, "overlap": 0.6, "min_overlap": 0.85}]}
            (w.dir / "texture" / "texture.json").write_text(json.dumps(rep))
            self.assertTrue(phases.texture_gate(w).startswith("texture: view back overlap 0.60 < 0.85, not projected"))


class RigArgs(unittest.TestCase):
    def test_absent_goes_to_rig_bl_only_when_set(self):
        for spec, want in (({}, None), ({"absent": ["wing", "tail"]}, "wing,tail")):
            with tempfile.TemporaryDirectory() as t:
                w = run.Work(Path(t))
                (w.dir / "monster.json").write_text(json.dumps(spec))
                cmds = []

                def bl(blend, script, *a, ok=(0,)):
                    cmds.append(a)
                    if script == "rig_bl.py":
                        (w.dir / "rig" / "gate.json").write_text('{"pass": true}')
                with mock.patch.object(phases, "_blender", bl), mock.patch.object(phases, "_author", lambda *a: None):
                    phases.rig_run(w)
                fit = [str(x) for x in cmds[-1]]
                self.assertEqual(fit[fit.index("--absent") + 1] if "--absent" in fit else None, want)


class PreviewExport(unittest.TestCase):
    def test_selected_target_and_modes_are_isolated_from_final_export(self):
        with tempfile.TemporaryDirectory() as t:
            w = run.Work(Path(t))
            (w.dir / "monster.json").write_text('{"modes":{"A1":{},"A2":{}}}')
            (w.dir / "state.json").write_text("{}")
            (w.dir / "stage").mkdir()
            (w.dir / "stage/final.json").write_text("{}")
            with mock.patch.object(phases.motion, "check") as check, mock.patch.object(phases, "_blender") as blender, \
                    mock.patch.object(phases, "_author") as author:
                legacy = phases.preview_export(w, "legacy", ["A2"])
                self.assertEqual(blender.call_args.args[2], "render")
                self.assertEqual(blender.call_args.args[-2:], ("--only", "A2"))
                self.assertEqual(author.call_args.args[1], "legacy")
                self.assertEqual(author.call_args.args[-2:], ("--only", "A2"))

                hd = phases.preview_export(w, "hd")
                self.assertEqual(blender.call_args.args[2], "export")
                self.assertEqual(author.call_args.args[1], "hd")
                self.assertEqual(check.call_count, 2)
                self.assertEqual(blender.call_count, 2)
                self.assertEqual(author.call_count, 2)
                with self.assertRaisesRegex(ValueError, "unknown legacy mode"):
                    phases.preview_export(w, "legacy", ["XX"])
                blender.side_effect = RuntimeError("render failed")
                with self.assertRaisesRegex(RuntimeError, "render failed"):
                    phases.preview_export(w, "legacy")
                self.assertEqual(set((w.dir / "preview-export").iterdir()), {legacy, hd})
            self.assertEqual((w.dir / "state.json").read_text(), "{}")
            self.assertEqual((w.dir / "stage/final.json").read_text(), "{}")


class Integrate(unittest.TestCase):
    def test_copies_maps_the_id_and_indexes(self):
        with tempfile.TemporaryDirectory() as t:
            t = Path(t)
            data = t / "proj/files/data"
            (data / "global/excel").mkdir(parents=True)
            (data / "hd/character").mkdir(parents=True)
            (data / "global/excel/monstats.txt").write_text("Id\tCode\nIskatu\tzz\n")
            (data / "hd/character/monsters.json").write_text('{\n "Other": "x"\n}\n', newline="")
            (data / "hd/model_lod_desc.bin").write_bytes(b"idx")
            w = run.Work(t / "w", {"project": str(t / "proj")})
            (w.dir / "stage/overlay/hd/character/enemy/u").mkdir(parents=True)
            (w.dir / "stage/overlay/hd/character/enemy/u/u.json").write_text("{}")
            (w.dir / "data/global/monsters/zz/cof").mkdir(parents=True)
            (w.dir / "data/global/monsters/zz/cof/zznuhth.cof").write_bytes(b"cof")
            (w.dir / "data/legacy_iskatu.json").write_text("{}")
            (w.dir / "monster.json").write_text('{"name": "iskatu", "unit": "u"}')
            calls = []
            with mock.patch.object(phases, "_author", lambda w, *a: calls.append(a[0])):
                outs = phases.integrate_run(w)
            self.assertEqual(calls, ["index", "manifest"])
            self.assertTrue((data / "hd/character/enemy/u/u.json").is_file())
            self.assertTrue((data / "global/monsters/zz/cof/zznuhth.cof").is_file())
            self.assertFalse((data / "legacy_iskatu.json").exists())
            self.assertEqual((data / "hd/character/monsters.json").read_bytes(), b'{\n "Other": "x",\n "Iskatu": "u"\n}\n')  # layout kept
            self.assertIn(str(data / "hd" / "model_lod_desc.bin"), outs)
            self.assertIn(str(data / "hd/character/enemy/u/u.json"), outs)     # copied files are outputs (a deleted one re-runs)
            self.assertIn(str(data / "global/monsters/zz/cof/zznuhth.cof"), outs)

    def test_missing_monstats_row_stops_with_the_phase(self):
        with tempfile.TemporaryDirectory() as t:
            t = Path(t)
            data = t / "proj/files/data"
            (data / "global/excel").mkdir(parents=True)
            (data / "hd/character").mkdir(parents=True)
            (data / "global/excel/monstats.txt").write_text("Id\tCode\nOther\tzz\n")
            (data / "hd/character/monsters.json").write_text("{}")
            (data / "hd/model_lod_desc.bin").write_bytes(b"idx")
            w = run.Work(t / "w", {"project": str(t / "proj")})
            (w.dir / "stage/overlay").mkdir(parents=True)
            (w.dir / "data").mkdir()
            (w.dir / "monster.json").write_text('{"name": "iskatu", "unit": "u"}')
            with self.assertRaises(RuntimeError):
                phases.integrate_run(w)


class Brief(unittest.TestCase):
    def test_byte_order_mark(self):
        with tempfile.TemporaryDirectory() as t:
            f = Path(t) / "brief.md"
            f.write_bytes("name: foo\ndonor: dn\nsize: 1\nproject: p\n".encode("utf-8-sig"))
            self.assertEqual(run.read_brief(f)["name"], "foo")


if __name__ == "__main__":
    unittest.main()
