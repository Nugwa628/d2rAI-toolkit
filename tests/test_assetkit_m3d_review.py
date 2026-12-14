"""assetkit.monster3d.review: rounds, clip timing, look/clips sheets (renderer replaced), stages sheet, stretch heat."""
from contextlib import redirect_stdout
from io import StringIO
import json
import shutil
import sys
import tempfile
import unittest
from unittest import mock
from pathlib import Path
from types import SimpleNamespace

try:
    import numpy as np
    from PIL import Image
except ImportError as _e:
    raise unittest.SkipTest("assetkit.monster3d.review needs numpy and Pillow: %s" % _e)

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from assetkit.monster3d import review  # noqa: E402


def fake_render(calls):
    """Stands in for run_all: writes what assetkit.view render would, a figure that moves with --time."""
    def run(cmds):
        for c in cmds:
            calls.append(c)
            out, name = Path(c[c.index("--out") + 1]), c[c.index("--name") + 1]
            w, h = map(int, c[c.index("--size") + 1].split("x"))
            t = float(c[c.index("--time") + 1])
            out.mkdir(parents=True, exist_ok=True)
            for d in c[c.index("--dir64") + 1].split(","):
                im = Image.new("RGBA", (w, h), (0, 0, 0, 0))
                x = int(w * 0.2 + 100 * t)
                im.paste((200, 50, 50, 255), (x, h // 4, x + w // 4, h * 3 // 4))
                im.save(out / ("%s_d%02d.png" % (name, int(d))))
    return run


MONSTER = {"modes": {"NU": {"clip": "neutral", "frames": 4, "speed": 128},
                     "WL": {"clip": "walk", "frames": 6, "speed": 256}}}


class Rounds(unittest.TestCase):
    def test_new_round_each_time_unless_named(self):
        with tempfile.TemporaryDirectory() as td:
            self.assertEqual(review.round_dir(td).name, "1")
            self.assertEqual(review.round_dir(td).name, "2")
            self.assertEqual(review.round_dir(td, 2).name, "2")
            self.assertEqual(review.round_dir(td).name, "3")


class ClipPlan(unittest.TestCase):
    def test_by_clip_or_code_and_game_time(self):
        with tempfile.TemporaryDirectory() as td:
            m = Path(td) / "monster.json"
            m.write_text(json.dumps(MONSTER), encoding="utf-8")
            nu = ("NU", "neutral", [review.frame_time(i, 128) for i in range(5)])
            wl = ("WL", "walk", [review.frame_time(i, 256) for i in range(7)])
            self.assertEqual(review.clip_plan(m), [nu, wl])
            self.assertEqual(review.clip_plan(m, ["wl"]), [wl])
            self.assertEqual(review.clip_plan(m, ["neutral"]), [nu])
            m.write_text(json.dumps({"modes": {"NU": dict(MONSTER["modes"]["NU"], hd_length=0.1)}}), encoding="utf-8")
            self.assertEqual(review.clip_plan(m)[0][2], [i * 0.1 / 4 for i in range(4)] + [0.1])  # 4 classic frames over the HD length
            m.write_text(json.dumps({"hd_clips": {"dash": {"from": "run", "hd_length": 0.6}}, "modes": {}}), encoding="utf-8")
            self.assertEqual(len(review.clip_plan(m, ["dash"])[0][2]) - 1, 8)                      # HD-only: 12.5 a second
            with self.assertRaises(SystemExit):
                review.clip_plan(m, ["attack9"])
        self.assertAlmostEqual(review.frame_time(5, 256), 0.2)
        self.assertAlmostEqual(review.frame_time(5, 128), 0.4)


class Resolve(unittest.TestCase):
    def test_state_machine_binding_wins_and_unbound_is_named(self):
        with tempfile.TemporaryDirectory() as td:
            d = Path(td) / "hd" / "character" / "enemy" / "u"
            d.mkdir(parents=True)
            (d / "u_state_machine.json").write_text(json.dumps({"states": [
                {"name": "sc", "stateId": 0, "modeId": 7, "animationBindings": {"hth": ["skill1"]}},
                {"name": "nu", "stateId": 1, "modeId": 1, "animationBindings": {"hth": ["neutral"]}}]}))
            plan = [("SC", "cast", [0.0, 0.1]), ("NU", "neutral", [0.0, 0.1]), ("WL", "walk", [0.0, 0.1])]
            out, notes = review.resolve_clips("hd/character/enemy/u.json", ["o=" + td], plan)
        self.assertEqual([c for _m, c, _t in out], ["skill1", "neutral", "walk"])
        self.assertTrue(any("cast" in n and "skill1" in n for n in notes))
        self.assertTrue(any(n.startswith("WL") for n in notes))

    def test_declared_overlay_state_wins_over_base_conventional_path(self):
        from assetkit.view import export_web, vfs

        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            overlay, base = root / "overlay", root / "base"
            for layer, state_file, clip in ((base, "u_state_machine.json", "cast"), (overlay, "boss.json", "skill1")):
                folder = layer / "hd/character/enemy/u"
                folder.mkdir(parents=True)
                (folder.with_suffix(".json")).write_text(json.dumps({"entities": [{"components": [{
                    "type": "UnitRootComponent", "state_machine_filename": "data/hd/character/enemy/u/" + state_file,
                }]}]}))
                (folder / state_file).write_text(json.dumps({"states": [
                    {"name": "sc", "stateId": 0, "modeId": 7, "animationBindings": {"hth": [clip]}}]}))
            roots = [str(overlay), str(base)]
            plan = [("SC", "cast", [0.0, 0.1])]
            unit = "data/HD/character/enemy/u.json"
            resolved, _ = review.resolve_clips(unit, roots, plan)
            self.assertEqual(resolved[0][1], "skill1")
            report = export_web.state_machine(vfs.Layered(vfs.parse_roots(roots)), unit, {}, None)
            self.assertEqual(report["modes"]["sc"]["clip"], "skill1")

    def test_edge(self):
        im = Image.new("RGBA", (20, 20), (0, 0, 0, 0))
        im.paste((255, 0, 0, 255), (5, 5, 10, 10))
        self.assertFalse(review.touches_edge(im))
        im.paste((255, 0, 0, 255), (0, 5, 3, 8))
        self.assertTrue(review.touches_edge(im))


class LookAndClips(unittest.TestCase):
    def test_look_renders_unit_and_native_at_x1_and_x4(self):
        calls = []
        with tempfile.TemporaryDirectory() as td:
            a = SimpleNamespace(work=td, round=None, facings="0,16,40", unit="u.json", native="hd/n.json",
                                root=["o", "base=g"], clip="neutral", time=0.0)
            p = review.look(a, render=fake_render(calls))
            self.assertTrue(p.exists())
            self.assertEqual(p.parent, Path(td) / "review" / "1")
            form = json.loads((p.parent / "look.json").read_text())
            self.assertEqual(sorted(form["scores"]), sorted(review.STILL_ITEMS))
            self.assertNotIn("pose_readability", form["scores"])         # a still cannot answer the clips item
            form["scores"]["seams"]["score"] = 2
            (p.parent / "look.json").write_text(json.dumps(form))
            review.look(a, render=fake_render([]))                        # a rerun keeps the reviewer's scores
            self.assertEqual(json.loads((p.parent / "look.json").read_text())["scores"]["seams"]["score"], 2)
            with Image.open(p) as im:
                self.assertGreater(im.size[0], 3 * 640)
                self.assertGreater(im.size[1], 4 * 640)
        self.assertEqual(sorted((c[4], c[c.index("--scale") + 1]) for c in calls),
                         [("hd/n.json", "1"), ("hd/n.json", "4"), ("u.json", "1"), ("u.json", "4")])
        for c in calls:
            self.assertIn("game", c)
            self.assertEqual(c.count("--root"), 2)

    def test_look_size(self):
        calls = []
        with tempfile.TemporaryDirectory() as td:
            a = SimpleNamespace(work=td, round=None, facings="0", unit="u.json", native="hd/n.json", root=["o"],
                                clip="neutral", time=0.0, size=320)
            review.look(a, render=fake_render(calls))
        self.assertEqual(sorted({c[c.index("--size") + 1] for c in calls}), ["1280x1280", "320x320"])

    def test_clips_grid_and_gif_at_game_speed(self):
        calls = []
        with tempfile.TemporaryDirectory() as td:
            m = Path(td) / "monster.json"
            m.write_text(json.dumps(MONSTER), encoding="utf-8")
            a = SimpleNamespace(work=td, round=None, facings="0,16", unit="u.json", monster=str(m), root=[],
                                clips=None, scale=1.0, size=180)
            out = review.clips(a, render=fake_render(calls))
            names = sorted(p.name for p in out)
            self.assertEqual(names, ["neutral.gif", "neutral_grid.png", "walk.gif", "walk_grid.png"])
            d = Path(td) / "review" / "1"
            with Image.open(d / "walk.gif") as g:
                self.assertEqual(g.n_frames, 6)
                self.assertEqual(g.info["duration"], 40)
                self.assertEqual(g.size[0] % 2, 0)
            with Image.open(d / "neutral.gif") as g:
                self.assertEqual(g.n_frames, 4)
                self.assertEqual(g.info["duration"], 80)
            with Image.open(d / "walk_grid.png") as im:
                w, h = im.size
            # cropped to the figure: far narrower than 6 uncropped 180 px cells per row
            self.assertLess(w, 80 + 6 * 184)
            self.assertLess(h, 20 + 2 * 184)
        times = sorted(float(c[c.index("--time") + 1]) for c in calls if "walk" in c)
        self.assertAlmostEqual(times[-1], 0.2)
        # speed 208: 49.2 ms a frame; the delays follow the game's clock instead of 20 x 40 ms
        dur = review.gif_durations([review.frame_time(i, 208) for i in range(21)])
        self.assertEqual(sum(dur), 980)
        self.assertEqual(set(dur), {40, 50})


class IncrementalClips(unittest.TestCase):
    def test_only_changed_clips_render_and_shared_deps_invalidate(self):
        from assetkit.monster3d import review_cache
        from assetkit.view import vfs

        with tempfile.TemporaryDirectory() as td, redirect_stdout(StringIO()):
            work = Path(td)
            overlay, base = work / "overlay", work / "base"
            for root in (overlay, base):
                (root / "u/animation").mkdir(parents=True)
            animation = overlay / "u/animation/combined.animations"
            animation.write_text('{"neutral":"n1","walk":"w1"}')
            state = overlay / "u/u_state_machine.json"
            state.write_text('{"states":[]}')
            for dep in ("body.model", "rig.skeleton", "albedo.texture"):
                (base / dep).write_text("v1")
            m = work / "monster.json"
            m.write_text(json.dumps(MONSTER))
            args = SimpleNamespace(work=work, round=None, facings="0", unit="data/u.json", monster=m,
                                   root=[str(overlay), str(base)], clips=None, scale=1.0, size=180,
                                   incremental=True, hide=[])

            def cycle():
                calls = []

                def render(cmds):
                    fake_render(calls)(cmds)
                    fs = vfs.Layered(vfs.parse_roots(args.root), track_inputs=True)
                    for dep in ("body.model", "rig.skeleton", "albedo.texture", "u/animation/combined.animations"):
                        fs.read(dep)
                    if fs.exists("optional.texture"):
                        fs.read("optional.texture")
                    for c in cmds:
                        self.assertIn("--track-inputs", c)
                        out, name = Path(c[c.index("--out") + 1]), c[c.index("--name") + 1]
                        (out / (name + ".metrics.json")).write_text(json.dumps({"input_hashes": fs.inputs}))

                written = review.clips(args, render=render)
                rendered = {c[c.index("--clip") + 1] for c in calls}
                return rendered, {p.name: p.read_bytes() for p in written}

            with mock.patch.object(review_cache, "animation_keys", side_effect=json.loads) as decode:
                both = {"walk", "neutral"}
                cold, outputs = cycle()
                self.assertEqual(cold, both)
                self.assertEqual(cycle(), (set(), outputs))
                self.assertEqual(decode.call_count, 1)
                relocated = work / "fresh-hd-export"
                shutil.copytree(overlay, relocated)
                args.root[0] = str(relocated)
                animation = relocated / animation.relative_to(overlay)
                state = relocated / state.relative_to(overlay)
                overlay = relocated
                self.assertEqual(cycle(), (set(), outputs))
                self.assertEqual(decode.call_count, 1)
                payload = next((work / "review-cache").glob("*/f00_d00.png"))
                payload.write_bytes(b"broken cache")
                self.assertEqual(len(cycle()[0]), 1)
                self.assertEqual(cycle(), (set(), outputs))
                index = next(p for p in (work / "review-cache").glob("*.json") if not p.name.startswith("animation-"))
                index.write_text('{"inputs": {}}')
                self.assertEqual(len(cycle()[0]), 1)
                self.assertEqual(cycle(), (set(), outputs))
                animation_index = next((work / "review-cache").glob("animation-*.json"))
                animation_index.write_text('{"clips": {}}')
                self.assertEqual(cycle(), (set(), outputs))
                self.assertEqual(decode.call_count, 2)
                animation.write_text('{"neutral":"n1","walk":"w2"}')
                self.assertEqual(cycle()[0], {"walk"})
                m.write_text(json.dumps({"modes": {**MONSTER["modes"], "WL": {"clip": "walk", "frames": 6, "speed": 208}}}))
                self.assertEqual(cycle()[0], {"walk"})
                (overlay / "optional.texture").write_text("newly resolved")
                self.assertEqual(cycle()[0], both)
                for dep in ("body.model", "rig.skeleton", "albedo.texture"):
                    (overlay / dep).write_text("override")
                    self.assertEqual(cycle()[0], both)
                args.root.reverse()
                self.assertEqual(cycle()[0], both)
                args.root.reverse()
                self.assertEqual(cycle()[0], both)
                state.write_text('{"states": []}')
                self.assertEqual(cycle()[0], both)
                args.clips = "WL"
                args.hide = ["part:weapon"]
                self.assertEqual(cycle()[0], {"walk"})
                self.assertEqual(cycle()[0], set())
                args.facings = "16"
                self.assertEqual(cycle()[0], {"walk"})
                args.size = 200
                self.assertEqual(cycle()[0], {"walk"})
                with mock.patch.object(review_cache, "tool_key", return_value="new-tool"):
                    self.assertEqual(cycle()[0], {"walk"})

    def test_animation_keys_include_the_curve_data_for_each_track_group(self):
        from assetkit.formats.d2r_model import Obj, Variant
        from assetkit.monster3d import review_cache

        curve = Obj(None, {"Controls": [1.0, 2.0]})

        def animation(name, data):
            track = {"Name": "bone", "PositionCurve": Variant(None, data),
                     "OrientationCurve": None, "ScaleShearCurve": None}
            return {"Name": name, "Duration": 1.0, "TrackGroups": [{"TransformTracks": [track]}]}

        tree = {"Animations": [animation("walk", curve), animation("neutral", Obj(None, {"Controls": [2.0]}))]}
        with mock.patch.object(review_cache.gr2, "load_tree", return_value=(None, tree)):
            old = review_cache.animation_keys(b"")
            curve["Controls"][1] = 3.0
            new = review_cache.animation_keys(b"")
        self.assertNotEqual(old["walk"], new["walk"])
        self.assertEqual(old["neutral"], new["neutral"])


class Stages(unittest.TestCase):
    def test_sheet_rows_per_stage_columns_per_view(self):
        with tempfile.TemporaryDirectory() as td:
            for s, views in (("1_raw", ["front", "side"]), ("2_game", ["front", "side", "head"])):
                f = Path(td) / s
                f.mkdir()
                for v in views:
                    Image.new("RGB", (64, 64), (90, 120, 160)).save(f / (v + ".png"))
            (Path(td) / "2_game" / "note.txt").write_text("Lost: crown filigree.", encoding="utf-8")
            a = SimpleNamespace(work=td, round=None, stage_dirs=[str(Path(td) / "1_raw"), str(Path(td) / "2_game")],
                                cell=100)
            p = review.stages(a)
            with Image.open(p) as im:
                self.assertEqual(im.size, (300 + 3 * 104, 20 + 2 * 104))
                # the missing head view of stage 1 is left empty
                self.assertEqual(im.getpixel((300 + 2 * 104 + 50, 20 + 50)), review.BG)
                self.assertEqual(im.getpixel((300 + 2 * 104 + 50, 20 + 104 + 50)), (90, 120, 160))


class Stretch(unittest.TestCase):
    def test_stretch_uses_the_skinned_reference_in_report_and_heatmap(self):
        from dataclasses import replace

        from assetkit.monster3d import common, s5_stretch
        from assetkit.view import gr2
        from assetkit.view.curves import Curve

        # The child moves a nearly collapsed edge out of the bind position in the skeleton's rest pose.
        ident = np.eye(4)
        child_iwt = ident.copy()
        child_iwt[0, 3] = -1
        bones = []
        for name, parent, x, iwt in (("root", -1, 0, ident), ("child", 0, 3, child_iwt)):
            transform = SimpleNamespace(position=[x, 0, 0], orientation=[0, 0, 0, 1], scale_shear=np.eye(3).ravel())
            bones.append(dict(Name=name, ParentIndex=parent, Transform=transform, InverseWorldTransform=iwt.T.ravel()))
        sk = gr2.Skeleton(dict(Name="fixture", Bones=bones))
        mesh = gr2.Mesh("body", np.array([[0, 0, 0], [0.01, 0, 0], [0, 1, 0]]),
                        np.tile([0, 0, 1.0], (3, 1)), np.tile([1, 0, 0, 1.0], (3, 1)),
                        np.zeros((3, 2)), np.array([[0, 1, 2]]), {}, sk.names,
                        np.array([[0, 0, 0, 0], [1, 0, 0, 0], [0, 0, 0, 0]]),
                        np.tile([1, 0, 0, 0], (3, 1)))

        def clip_at(name, *xs):
            positions = np.array([[x, 0, 0.0] for x in xs])
            return gr2.Clip(name, float(len(xs) - 1), {"child": {}}, {
                ("child", "PositionCurve"): Curve("fixture", 1, np.arange(len(xs)), positions, 3),
                ("child", "OrientationCurve"): Curve("fixture", 0, np.array([0.0]), None, 4),
                ("child", "ScaleShearCurve"): Curve("fixture", 0, np.array([0.0]), None, 9),
            })

        clips = {clip.name: clip for clip in (gr2.Clip("rest", 0.0, {}), clip_at("neutral", 6), clip_at("smear", 6, 17))}
        old_rest, *_ = gr2.skin(mesh, sk, gr2.pose_at(sk, None, 0.0))
        self.assertGreater(s5_stretch.edge_stretch(mesh.pos, old_rest, mesh.tris)[0].max(), 200)
        rest = s5_stretch.check_loaded([mesh], sk, clips, ["rest"])["rest"]["worst"]
        self.assertEqual((rest["max"], rest["excess"]), (1.0, 0.0))
        reports = s5_stretch.check_loaded([mesh], sk, clips, ["neutral", "smear"], reference_clip="neutral")
        self.assertEqual((reports["neutral"]["worst"]["max"], reports["neutral"]["worst"]["excess"]), (1.0, 0.0))
        self.assertEqual(reports["smear"]["worst"]["t"], 1.0)
        self.assertGreater(reports["smear"]["worst"]["max"], 3.0)
        self.assertGreater(reports["smear"]["worst"]["excess"], 0.0)

        with tempfile.TemporaryDirectory() as work, mock.patch.object(s5_stretch, "load", return_value=([mesh], sk, clips)):
            for name, reference, colour in (("rest", [], (60, 90, 200)),
                                             ("neutral", ["--reference-clip", "neutral"], (60, 90, 200)),
                                             ("smear", ["--reference-clip", "neutral"], (220, 40, 30))):
                with self.subTest(clip=name):
                    review.main(["stretch", "--work", work, "--round", "1", "--facings", "0",
                                 "unused-overlay", "--clip", name, *reference])
                    with Image.open(Path(work) / "review" / "1" / f"stretch_{name}.png") as image:
                        self.assertTrue(np.all(np.asarray(image.convert("RGB")) == colour, axis=-1).any())

            with mock.patch.dict(common.MONSTER, {"part_bone": "child"}):
                for override, expected in (([], "t 0.000 max 1.00"), (["--part-bone", ""], "t 1.000 max 3.20")):
                    with self.subTest(override=override), redirect_stdout(StringIO()) as output:
                        review.main(["stretch", "--work", work, "--facings", "0", "unused-overlay",
                                     "--clip", "smear", "--reference-clip", "neutral", *override])
                        self.assertIn(expected, output.getvalue())

            # Every edge of this face has zero length in the chosen reference, even though the clip opens it.
            collapsed = replace(mesh, tris=np.array([[0, 1, 1]]))
            clips["collapsed"] = clip_at("collapsed", 0.99)
            for time_option in ([], ["--time", "1"]):
                with self.subTest(time_option=time_option), mock.patch.object(
                    s5_stretch, "load", return_value=([collapsed], sk, clips)
                ), self.assertRaisesRegex(SystemExit, "no usable stretch edges"):
                    review.main(["stretch", "--work", work, "unused-overlay", "--clip", "smear",
                                 "--reference-clip", "collapsed", *time_option])

    def test_collapsed_edge_is_excluded_from_ratio_and_excess_when_it_reopens(self):
        from assetkit.monster3d import s5_stretch

        reference = np.array([[0, 0, 0], [0, 0, 0], [100, 0, 0]], float)
        posed = reference.copy()
        posed[1, 1] = 1
        tris = np.array([[0, 1, 2]])
        ratios, excess = s5_stretch.edge_stretch(reference, posed, tris)
        self.assertEqual(len(ratios), 2)
        self.assertEqual(float(excess.sum()), 0.0)
        self.assertEqual(review.tri_stretch(reference, posed, tris)[0], ratios.max())

    def test_reference_clip_requires_a_value(self):
        from assetkit.monster3d import s5_stretch

        with mock.patch.object(sys, "argv", ["s5_stretch", "overlay", "--reference-clip"]):
            with self.assertRaisesRegex(SystemExit, "--reference-clip requires a value"):
                s5_stretch.main()

    def test_triangle_ratio_and_heat(self):
        bind = np.array([[0, 0, 0], [1, 0, 0], [0, 1, 0], [1, 1, 0]], float)
        tris = np.array([[0, 1, 2], [1, 3, 2]])
        posed = bind.copy()
        posed[3] = [3, 1, 0]  # pulls vertex 3 out
        r = review.tri_stretch(bind, posed, tris)
        self.assertAlmostEqual(r[0], 1.0)
        self.assertAlmostEqual(r[1], 3.0)
        self.assertEqual(tuple(review.heat(1.0)), (60, 90, 200))
        self.assertEqual(tuple(review.heat(3.0)), (220, 40, 30))

    def test_heat_view_paints_the_stretched_part_red(self):
        # a quad standing in the y-up model, its right half pulled far out
        bind = np.array([[-1, 0, 0], [0, 0, 0], [1, 0, 0], [-1, 2, 0], [0, 2, 0], [1, 2, 0]], float)
        tris = np.array([[0, 1, 4], [0, 4, 3], [1, 2, 5], [1, 5, 4]])
        posed = bind.copy()
        posed[[2, 5], 0] = 4
        im = np.asarray(review.heat_view([(bind, posed, tris)], 0, size=200))
        red = (im[..., 0] > 200) & (im[..., 1] < 60)
        blue = (im[..., 2] > 180) & (im[..., 0] < 80)
        self.assertGreater(red.sum(), 100)
        self.assertGreater(blue.sum(), 0)


class Batching(unittest.TestCase):
    def test_run_all_splits_the_commands_into_batch_processes_and_reports_a_failure(self):
        cmds = [review.render_cmd("a.json", [], "out", "f%02d" % i, [0]) for i in range(10)]
        seen = []

        class Proc:
            returncode = 0

            def __init__(self, argv, **kw):
                seen.append((argv[1:4], json.loads(Path(argv[4]).read_text(encoding="utf-8"))))

            def communicate(self):
                return b"", b"boom"

            def poll(self):
                return self.returncode

        with mock.patch.object(review.subprocess, "Popen", Proc):
            review.run_all(cmds, jobs=4)
        self.assertEqual(len(seen), 4)
        self.assertEqual(seen[0][0], ["-m", "assetkit.view", "batch"])
        self.assertEqual([c for _, chunk in seen for c in chunk], [c[3:] for c in cmds])
        Proc.returncode = 1
        with mock.patch.object(review.subprocess, "Popen", Proc), self.assertRaisesRegex(SystemExit, "boom"):
            review.run_all(cmds, jobs=4)

    def test_batch_loads_each_unit_once(self):
        from assetkit.view import cli
        made, ran = [], []

        class Session:
            def __init__(self, a, log):
                made.append(a.asset)

        argvs = [["render", n, "--time", str(i)] for i, n in enumerate(["a", "a", "b", "a"])]
        with tempfile.TemporaryDirectory() as td:
            f = Path(td) / "b.json"
            f.write_text(json.dumps(argvs), encoding="utf-8")
            with mock.patch.object(cli, "Session", Session),                     mock.patch.dict(cli.COMMANDS, {"render": lambda a, log, S: ran.append((a.asset, S.a.time))}):
                cli.batch_cmd(f)
        self.assertEqual(made, ["a", "b"])
        self.assertEqual(ran, [("a", 0.0), ("a", 1.0), ("b", 2.0), ("a", 3.0)])


if __name__ == "__main__":
    unittest.main()
