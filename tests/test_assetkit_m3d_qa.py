"""assetkit.monster3d.qa: IoU, colour difference, speckle/islands, HD-vs-Legacy sheet match, judge contract, routing, retries."""
import hashlib
import json
import sys
import tempfile
import unittest
from unittest import mock
from pathlib import Path

try:
    import numpy as np, scipy  # noqa: E401,F401
    from PIL import Image  # noqa: F401
    import skimage  # noqa: F401
except ImportError as _e:
    raise unittest.SkipTest("qa needs numpy, Pillow, scipy, scikit-image: %s" % _e)

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from assetkit.monster3d import qa, run  # noqa: E402


def box(x0, y0, x1, y1, n=64):
    m = np.zeros((n, n), bool)
    m[y0:y1, x0:x1] = True
    return m


class Measures(unittest.TestCase):
    def test_overlap_is_texprojs_metric_on_normalised_masks(self):
        a = box(2, 2, 20, 40)
        self.assertGreater(qa.overlap(a, box(30, 10, 39, 30)), 0.95)               # same shape, other size and place
        self.assertLess(qa.overlap(box(2, 2, 10, 60), box(2, 2, 60, 10)), 0.5)     # tall vs wide
        self.assertEqual(qa.overlap(np.zeros((8, 8), bool), box(0, 0, 4, 4, 8)), 0.0)

    def test_iou_ignores_scale_and_position_not_shape(self):
        self.assertGreater(qa.iou(box(2, 2, 20, 40), box(30, 10, 39, 30)), 0.85)    # same 9:20 shape, other size
        self.assertLess(qa.iou(box(2, 2, 10, 60), box(2, 2, 60, 10)), 0.2)          # tall vs wide
        self.assertEqual(qa.iou(np.zeros((8, 8), bool), box(0, 0, 4, 4, 8)), 0.0)

    def test_colour_delta_same_vs_other_colours(self):
        def fig(c):
            a = np.full((120, 100, 3), 90, np.uint8)
            a[20:100, 20:80] = c
            return Image.fromarray(a), (a != 90).any(-1)
        red, mr = fig((200, 10, 10))
        blue, mb = fig((10, 10, 200))
        self.assertLess(qa.colour_delta(red, mr, red, mr), 1.0)
        self.assertGreater(qa.colour_delta(red, mr, blue, mb), 40.0)

    def test_speckle_and_islands(self):
        m = box(40, 40, 200, 200, 256)
        m[5, 5] = m[7, 9] = True                            # two specks
        m[10:30, 220:250] = True                            # one real detached piece
        self.assertEqual(qa.speckle_islands(m, 0.002, 256), (2, 1))

    def test_render_silhouette_is_alpha(self):
        a = np.zeros((10, 10, 4), np.uint8)
        a[2:5, 2:5] = (9, 9, 9, 255)
        self.assertEqual(qa.silhouette(Image.fromarray(a, "RGBA")).sum(), 9)

    def test_sheet_match_uses_silhouette_not_colour(self):
        from assetkit.monster3d.author import SHEET_LEGACY_BG as G, SHEET_TILE as T
        s = np.zeros((2 * T, 8 * T, 3), np.uint8)
        s[T:] = G
        for c in range(8):
            s[60:140, c * T + 60:c * T + 100] = (200, 30, 30)
            s[T + 60:T + 140, c * T + 60:c * T + 100] = (255, 255, 255) if c == 3 else (30, 90, 200)   # hover highlight
        self.assertTrue(all(x > 0.99 for x in qa.sheet_match(Image.fromarray(s))))


class OverlapIsAdvice(unittest.TestCase):
    def test_low_overlap_is_advice_not_a_failure(self):
        with tempfile.TemporaryDirectory() as t:
            w = run.Work(Path(t)); r = Path(t) / "qa" / "1"; (r / "views").mkdir(parents=True)
            fig = np.zeros((64, 64, 4), np.uint8); fig[10:50, 20:40] = 255
            Image.fromarray(fig).save(r / "views" / "f_k0.png")
            Image.fromarray(fig).save(r / "hdleg.png")
            opened = []
            real_open = qa.Image.open
            def track(*a, **k):                                     # close every image measure opens (Windows locks)
                im = real_open(*a, **k); opened.append(im); return im
            other = box(0, 0, 64, 20)                               # a concept far from the render
            with mock.patch.object(qa, "concept_masks", return_value={"front": (None, other, None)}), \
                    mock.patch.object(qa, "colour_delta", return_value=1.0), \
                    mock.patch.object(qa, "sheet_match", return_value=[1.0]), \
                    mock.patch.object(qa, "sheets"), mock.patch.object(qa.Image, "open", track):
                res = qa.measure(w, r, {})
            for im in opened:
                im.close()
        self.assertLess(res["numbers"]["overlap_front"], 0.85)
        self.assertEqual(res["failures"], [])
        self.assertEqual(len(res["advice"]), 1)
        self.assertIn("silhouette overlap front", res["advice"][0])


class RetiredKey(unittest.TestCase):
    def test_iou_min_warns_and_names_overlap_min(self):
        import contextlib, io
        with tempfile.TemporaryDirectory() as d:
            qa._warned.clear(); w = run.Work(Path(d)); w.cfg["qa"] = {"iou_min": 0.5}
            err = io.StringIO()
            with contextlib.redirect_stderr(err):
                c = qa.cfg(w)
        self.assertIn("overlap_min", err.getvalue())
        self.assertEqual(c["overlap_min"], 0.85)


class Rounds(unittest.TestCase):
    def setUp(self):
        self.t = tempfile.TemporaryDirectory()
        self.w = run.Work(Path(self.t.name))
        self.r = self.w.dir / "qa" / "1"
        self.r.mkdir(parents=True)
        for n in qa.SHEETS:
            (self.r / (n + ".png")).write_bytes(n.encode())

    def tearDown(self):
        self.t.cleanup()

    def result(self, failures=()):
        (self.r / "result.json").write_text(json.dumps({"numbers": {}, "failures": list(failures), "inputs_sha": "x"}))

    def judge(self, scores, **over):
        j = {"round": 1, "sheets": {}, "sha256": qa._sheet_hashes(self.r),
             "rubric": {k: {"question": q, "score": scores.get(k)} for k, (q, o) in qa.RUBRIC.items()}}
        j.update(over)
        (self.r / "judge.json").write_text(json.dumps(j))

    def all_(self, v):
        return {k: v for k in qa.RUBRIC}

    def test_numeric_failure_routes_to_owner_and_skips_judge(self):
        self.result([{"owner": "texture", "msg": "colour"}, {"owner": "image3d", "msg": "iou"}])
        msg, own = qa.evaluate(self.w)
        self.assertEqual(own, "texture")
        self.assertIn("colour", msg)

    def test_missing_file_or_scores_stop_and_are_not_a_pass(self):
        self.result()
        msg, own = qa.evaluate(self.w)                        # no judge.json at all: no crash
        self.assertTrue(msg.startswith(qa.AWAIT))
        self.assertIsNone(own)
        self.judge({})
        self.assertTrue(qa.gate(self.w).startswith(qa.AWAIT))
        self.judge({k: 5 for k in list(qa.RUBRIC)[:-1]})      # one still missing
        self.assertIsNotNone(qa.gate(self.w))
        self.judge(self.all_(9))                              # out of range
        self.assertIsNotNone(qa.gate(self.w))
        (self.r / "judge.json").write_text("{not json")
        self.assertTrue(qa.gate(self.w).startswith(qa.AWAIT))

    def test_unscored_is_not_judged_and_author_scores_only_advise(self):
        import contextlib
        import io
        self.result()
        self.judge({})
        self.assertTrue(qa.gate(self.w).startswith(qa.AWAIT))         # every score still null: never a pass
        self.assertIn("not judged", qa.gate(self.w))
        self.judge(self.all_(4))
        qa._advised.clear()
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertEqual(qa.evaluate(self.w), (None, None))      # advice, not a stop
            other = Path(self.t.name) / "other"                      # a second workspace at the same round number
            (other / "qa" / "1").mkdir(parents=True)
            for f in self.r.iterdir():
                (other / "qa" / "1" / f.name).write_bytes(f.read_bytes())
            w2 = run.Work(other)
            self.assertEqual(qa.evaluate(w2), (None, None))
        self.assertEqual(out.getvalue().count("judged by the author"), 2)
        self.judge(self.all_(4), scored_by="reviewer")
        qa._advised.clear()
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertEqual(qa.evaluate(self.w), (None, None))
        self.assertNotIn("judged by the author", out.getvalue())

    def test_scores_pass_or_route_to_worst_items_owner(self):
        self.result()
        self.judge(self.all_(4))
        self.assertEqual(qa.evaluate(self.w), (None, None))
        self.judge({**self.all_(4), "seams": 2, "pose_readability": 1})
        msg, own = qa.evaluate(self.w)
        self.assertEqual(own, "clips")
        self.assertIn("seams=2", msg)

    def test_forged_contract_is_rejected(self):
        self.result()
        self.judge({**self.all_(4), "seams": 2}, min=1)       # a lowered threshold in the file is ignored
        self.assertIsNotNone(qa.gate(self.w))
        self.assertEqual(qa.owner(self.w), "texture")
        self.judge(self.all_(5), rubric={})                   # emptied rubric: not a pass
        self.assertTrue(qa.gate(self.w).startswith(qa.AWAIT))
        self.judge(self.all_(5), rubric={"seams": {"score": 5}})
        self.assertTrue(qa.gate(self.w).startswith(qa.AWAIT))
        self.judge(self.all_(5), round=2)                     # copied from another round
        self.assertTrue(qa.gate(self.w).startswith(qa.AWAIT))
        self.judge(self.all_(5))
        self.assertIsNone(qa.gate(self.w))
        (self.r / "look.png").write_bytes(b"changed sheet")   # scores belong to other sheets now
        self.assertTrue(qa.gate(self.w).startswith(qa.AWAIT))

    def test_config_min_applies(self):
        self.result()
        self.judge(self.all_(3))
        self.assertIsNone(qa.gate(self.w))
        self.w.cfg["qa"] = {"judge_min": 4}
        self.assertIsNotNone(qa.gate(self.w))

    def test_round_key_follows_assets_concept_and_thresholds(self):
        (self.w.dir / "stage" / "overlay").mkdir(parents=True)
        (self.w.dir / "concept").mkdir()
        (self.w.dir / "concept" / "front.png").write_bytes(b"c")
        k0 = qa.inputs_sha(self.w)
        self.assertEqual(k0, qa.inputs_sha(self.w))
        (self.w.dir / "stage" / "overlay" / "m.bin").write_bytes(b"1")
        k1 = qa.inputs_sha(self.w)
        (self.w.dir / "concept" / "front.png").write_bytes(b"d")
        k2 = qa.inputs_sha(self.w)
        self.w.cfg["qa"] = {"overlap_min": 0.5}
        k3 = qa.inputs_sha(self.w)
        self.assertEqual(len({k0, k1, k2, k3}), 4)

    def test_saved_overlap_failure_becomes_advice_in_place(self):
        # a round saved before overlap became advice: same inputs, a blocking overlap failure, no judge.json
        key = qa.inputs_sha(self.w)
        (self.r / "result.json").write_text(json.dumps({"numbers": {}, "inputs_sha": key, "failures": [
            {"owner": "image3d", "msg": "silhouette overlap 0.70 < 0.85"}]}))
        with mock.patch.object(qa, "measure") as m:
            qa.run(self.w)
        m.assert_not_called()                                 # nothing re-measured, no new round
        self.assertFalse((self.w.dir / "qa" / "2").exists())
        res = json.loads((self.r / "result.json").read_text())
        self.assertEqual(res["failures"], [])
        self.assertIn("silhouette overlap 0.70 < 0.85", res["advice"])
        self.assertTrue((self.r / "judge.json").exists())
        self.assertTrue(qa.gate(self.w).startswith(qa.AWAIT))  # now waits for scores, not on overlap

    def test_judged_round_and_other_failures_are_kept(self):
        key = qa.inputs_sha(self.w)
        (self.r / "result.json").write_text(json.dumps({"numbers": {}, "inputs_sha": key, "failures": []}))
        self.judge(self.all_(4))
        before = (self.r / "judge.json").read_text()
        qa.run(self.w)
        self.assertEqual((self.r / "judge.json").read_text(), before)
        self.assertIsNone(qa.gate(self.w))
        (self.r / "result.json").write_text(json.dumps({"numbers": {}, "inputs_sha": key, "failures": [
            {"owner": "image3d", "msg": "silhouette overlap 0.70 < 0.85"}, {"owner": "texture", "msg": "colour 30 > 20"}]}))
        qa.run(self.w)
        res = json.loads((self.r / "result.json").read_text())
        self.assertEqual([x["msg"] for x in res["failures"]], ["colour 30 > 20"])
        self.assertEqual(qa.owner(self.w), "texture")


class Retry(unittest.TestCase):
    def setUp(self):
        self.t = tempfile.TemporaryDirectory()
        self.w = Path(self.t.name)
        self.saved = run.PHASES[:]
        self.calls = []

    def tearDown(self):
        run.PHASES[:] = self.saved
        self.t.cleanup()

    def ph(self, name, **kw):
        def go(w):
            self.calls.append(name)
            (w.dir / (name + ".out")).write_text(str(len(self.calls)))
            return [name + ".out"]
        return run.Phase(name, lambda w: [], go, needs_approval=False, **kw)

    def test_failure_reruns_owner_and_every_phase_after_it(self):
        n = []

        def gate(w):                       # fails twice, then passes: needs the upstream change to be seen
            n.append(1)
            return "bad" if len(n) < 3 else None
        (self.w / "author.json").write_text('{"max_rounds": 3}')   # rerolls only when the artist asks
        run.PHASES[:] = [self.ph("a"), self.ph("texture"), self.ph("rig"), self.ph("export"), self.ph("qa", gate=gate, owner=lambda w: "texture")]
        self.assertEqual(run.run(self.w), 0)
        self.assertEqual(self.calls, ["a", "texture", "rig", "export", "qa"] + ["texture", "rig", "export", "qa"] * 2)

    def test_retry_is_capped_and_waiting_does_not_retry(self):
        run.PHASES[:] = [self.ph("texture"), self.ph("qa", gate=lambda w: "bad", owner=lambda w: "texture")]
        self.assertEqual(run.run(self.w), 1)
        self.assertEqual(self.calls.count("texture"), 1)      # default: no reroll
        self.calls.clear(); (self.w / "state.json").unlink()
        (self.w / "author.json").write_text('{"max_rounds": 3}')
        self.assertEqual(run.run(self.w), 1)
        self.assertEqual(self.calls.count("texture"), 4)      # first run + 3 rounds
        (self.w / "author.json").unlink()
        self.calls.clear()
        run.PHASES[:] = [self.ph("texture"), self.ph("qa", gate=lambda w: "wait", owner=lambda w: None)]
        (self.w / "state.json").unlink()
        self.assertEqual(run.run(self.w), 1)
        self.assertEqual(self.calls, ["texture", "qa"])

    def test_owner_function_must_name_an_earlier_phase(self):
        for bad in ("qa", "later", "nowhere"):
            run.PHASES[:] = [self.ph("texture"), self.ph("qa", gate=lambda w: "bad", owner=lambda w, b=bad: b), self.ph("later")]
            with self.assertRaises(SystemExit):
                run.run(self.w)

    def test_default_wiring(self):
        run.PHASES[:] = self.saved
        run.check_phases()
        by = {p.name: p for p in run.PHASES}
        self.assertTrue(callable(by["qa"].owner))
        self.assertEqual(by["export"].owner, "clips")
        self.assertEqual(by["refine"].owner, "image3d")


class MeshGate(unittest.TestCase):
    def test_fails_closed_without_refine_output(self):
        with tempfile.TemporaryDirectory() as d:
            self.assertIn("no mesh.npz", qa.mesh_gate(run.Work(Path(d))))

    def test_checks_refine_output(self):
        v = np.array([[0, 0, 0], [1, 0, 0], [0, 1, 0], [0, 0, 1]], float)
        f = np.array([[0, 2, 1], [0, 1, 3], [1, 2, 3], [0, 3, 2]])
        with tempfile.TemporaryDirectory() as d:
            np.savez(Path(d) / "mesh.npz", verts=v, faces=f)
            self.assertIsNone(qa.mesh_gate(run.Work(Path(d))))
            np.savez(Path(d) / "mesh.npz", verts=v, faces=f[:3])           # open tetrahedron
            self.assertIn("mesh gate", qa.mesh_gate(run.Work(Path(d))))


if __name__ == "__main__":
    unittest.main()
