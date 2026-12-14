"""Offline checklist fixtures. All crops are synthetic PNGs."""
import hashlib
import io
import json
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "testing"))
from game_ctl import Image  # noqa: E402
from monster_checklist import main, render_checklist  # noqa: E402


class Checklist(unittest.TestCase):
    def setUp(self):
        self.work = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.game = self.work / "game"
        for renderer in ("hd", "legacy"):
            (self.game / renderer).mkdir(parents=True)

    def crop(self, renderer, name, data=None, **extra):
        if data is None:
            data = Image(1, 1, b"\x11\x22\x33").png()
        (self.game / renderer / name).write_bytes(data)
        return {"crop": name, "sha256": hashlib.sha256(data).hexdigest(), **extra}

    def report(self, **check):
        (self.game / "check.json").write_text(json.dumps(check), encoding="utf-8")

    def run_checklist(self, monster):
        spec = self.work / "monster.json"
        spec.write_text(json.dumps(monster), encoding="utf-8")
        with redirect_stdout(io.StringIO()):
            return main(["--monster", str(spec), "--work", str(self.work)])

    def test_expected_and_captured_rows_follow_the_spec_into_qa(self):
        monster = {"name": "test_boss", "unit": "test_unit", "modes": {key: {} for key in ("NU", "WL", "DT", "DD", "SQ")},
                   "aliases": {"run": "walk"}, "hd_clips": {"unused": {}},
                   "skills": {"644": {"name": "Charge", "clips": ["dash", "dash_alt"]},
                              "645": {"name": "Cast", "clips": ["cast"]}},
                   "mode_review": {"disabled": {"S3": "Unused by this variant",
                                                "DD": {"legacy": "The body disappears"}},
                                   "sequence_steps": {"644": {"0": "Start", "1": "Impact"}}}}
        self.assertEqual(self.run_checklist(monster), 0)
        path = self.game / "checklist.md"
        before = path.read_text(encoding="utf-8")
        self.assertIn("| WL | Missing — renderer pass not recorded | Missing — renderer pass not recorded |", before)
        self.report(name="test_boss", unit="test_unit", build_sha="a" * 40, loader_version="1.4.0-test", monster_row=42,
                    hd={"captured": {"NU": self.crop("hd", "NU.png", full="NU_full.png"),
                                     "SQ": self.crop("hd", "SQ.png"),
                                     "SQ:644:0": self.crop("hd", "charge start.png"),
                                     "DT": self.crop("hd", "DT.png"), "DD": self.crop("hd", "DD.png")},
                        "missing": ["WL"], "missing_reasons": {"WL": "AI stayed idle"}},
                    legacy={"captured": {"WL": self.crop("legacy", "WL.png"), "DT": self.crop("legacy", "DT.png")},
                            "missing": ["NU"]})
        self.assertEqual(self.run_checklist(monster), 0)
        report = path.read_text(encoding="utf-8")
        self.assertIn("| NU | Verified — [crop](hd/NU.png), [full frame](hd/NU_full.png) | Missing — pass reported no capture |", report)
        self.assertIn("| WL | Missing — AI stayed idle | Verified — [crop](legacy/WL.png) |", report)
        self.assertIn("| S3 | Not applicable — Unused by this variant | Not applicable — Unused by this variant |", report)
        self.assertIn("| DT (death) | Verified — [crop](hd/DT.png) | Verified — [crop](legacy/DT.png) |", report)
        self.assertIn("| DD (corpse) | Verified — [crop](hd/DD.png) | Not applicable — The body disappears |", report)
        self.assertIn("| SQ:644:0 (Charge) — Start | Verified — [crop](hd/charge%20start.png) |", report)
        self.assertIn("| SQ:644:1 (Charge) — Impact | Missing — no capture listed |", report)
        self.assertIn("| SQ:645:0 (Cast) | Missing — no capture listed |", report)
        self.assertIn("**Build SHA** " + "a" * 40, report)
        self.assertIn("**Loader version** 1.4.0-test", report)
        self.assertIn("**Monster row** 42", report)
        self.assertIn("[check.json](check.json)", report)
        self.assertNotIn("| RN |", report)
        self.assertNotIn("unused", report)
        self.assertNotIn("dash_alt", report)

    def test_only_readable_and_attributed_live_crops_clear_missing_cells(self):
        # A stray preview exists at the expected path, but only report entries carry live evidence.
        self.crop("hd", "WL.png")
        changed = self.crop("hd", "DT.png")
        (self.game / "hd" / "DT.png").write_bytes(b"changed")
        missing = self.crop("hd", "DD.png")
        (self.game / "hd" / "DD.png").unlink()
        self.report(hd={"captured": {"NU": self.crop("hd", "preview.png", source="offline"),
                                    "A1": self.crop("hd", "A1.png", data=b"broken"),
                                    "A2": {"crop": "../offline.png"}, "DT": changed, "DD": missing},
                        "missing": []})
        monster = {"name": "test_boss", "modes": {key: {} for key in ("NU", "WL", "A1", "A2", "DT", "DD")}}
        report = render_checklist(monster, self.game, build_sha="b" * 40, loader_version="1.4.0-test", monster_row=0)
        self.assertIn("| NU | Missing — capture is not live evidence |", report)
        self.assertIn("| WL | Missing — no capture listed |", report)
        self.assertIn("| A1 | Missing — [crop](hd/A1.png) is not a readable PNG |", report)
        self.assertIn("| A2 | Missing — expected a capture filename in the renderer folder |", report)
        self.assertIn("| DT (death) | Missing — [crop](hd/DT.png) has no matching recorded SHA-256 |", report)
        self.assertIn("| DD (corpse) | Missing — cannot read [crop](hd/DD.png) |", report)
        self.assertIn("**Monster row** 0", report)

    def test_conflicting_monster_and_build_metadata_raise(self):
        monster = {"name": "test_boss", "modes": {"NU": {}}}
        self.report(name="another_boss")
        with self.assertRaisesRegex(ValueError, "name does not match"):
            render_checklist(monster, self.game)
        self.report(name="test_boss", build_sha="a" * 40)
        with self.assertRaisesRegex(ValueError, "Build SHA does not match"):
            render_checklist(monster, self.game, build_sha="b" * 40)

    def test_cli_reports_a_malformed_capture_without_a_traceback(self):
        self.report(hd={"captured": {"NU": "NU.png"}})
        errors = io.StringIO()
        with redirect_stderr(errors), self.assertRaises(SystemExit) as exc:
            self.run_checklist({"name": "test_boss", "modes": {"NU": {}}})
        self.assertEqual(exc.exception.code, 1)
        self.assertEqual(errors.getvalue(), "monster_checklist: check.json hd capture for NU must be an object\n")

    def test_cli_reports_missing_pillow(self):
        self.report(hd={"captured": {"NU": self.crop("hd", "NU.png")}})
        errors = io.StringIO()
        with patch.dict(sys.modules, {"PIL": None}), redirect_stderr(errors), self.assertRaises(SystemExit) as exc:
            self.run_checklist({"name": "test_boss", "modes": {"NU": {}}})
        self.assertEqual(exc.exception.code, 1)
        self.assertEqual(errors.getvalue(), "monster_checklist: Pillow is required to check recorded PNGs\n")


if __name__ == "__main__":
    unittest.main()
