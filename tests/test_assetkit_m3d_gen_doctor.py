"""gen doctor: per adapter, the settings it needs, set and present on disk; the selected one marked."""
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from assetkit.monster3d import gen  # noqa: E402
from assetkit.monster3d.gen import doctor  # noqa: E402


class Doctor(unittest.TestCase):
    def test_present_missing_and_unset(self):
        with tempfile.TemporaryDirectory() as td:
            py, repo = Path(td) / "python.exe", Path(td) / "repo"
            py.write_text("")
            repo.mkdir()
            cfg = {"mesh": "triposg", "triposg_python": py, "triposg_repo": repo,
                   "triposg_weights": Path(td) / "gone", "files_dir": td}
            rep = {(k, n): (sel, ok, rows) for k, n, sel, ok, rows in doctor.report(cfg, which=lambda _x: None)}
        sel, ok, rows = rep[("mesh", "triposg")]
        self.assertTrue(sel)
        self.assertFalse(ok)
        self.assertEqual([(k, p) for k, _v, p in rows],
                         [("triposg_python", ""), ("triposg_repo", ""), ("triposg_weights", "missing on disk")])
        self.assertFalse(rep[("mesh", "trellis2")][0])                       # not the selected one
        self.assertEqual(rep[("mesh", "trellis2")][2][0][2], "not set")
        self.assertTrue(rep[("image", "files")][1])
        self.assertFalse(rep[("image", "codex")][1])                         # no codex on PATH, none configured
        self.assertTrue(rep[("image", "codex")][0])                          # the default image adapter
        self.assertEqual({n for _k, n in rep}, set(gen.MESH) | set(gen.IMAGE))

    def test_codex_on_path(self):
        rows = doctor.check("codex", "image", {}, which=lambda _x: "C:/bin/codex.exe")
        self.assertEqual(rows, [("codex", "C:/bin/codex.exe", "")])

    def test_configured_codex_name_and_unset_files_dir(self):
        rows = doctor.check("codex", "image", {"codex": "codex"}, which=lambda x: "C:/bin/codex.exe" if x == "codex" else None)
        self.assertEqual(rows, [("codex", "C:/bin/codex.exe", "")])         # a name on PATH, not a path on disk
        self.assertEqual(doctor.check("files", "image", {}), [("files_dir", None, "")])   # optional: direct paths work

    def test_cli_prints_the_report(self):
        import contextlib
        import io
        from unittest import mock
        from assetkit.monster3d.gen import cli
        out = io.StringIO()
        with mock.patch.object(gen, "settings", return_value={}), contextlib.redirect_stdout(out):
            self.assertEqual(cli.main(["doctor"]), 0)
        self.assertRegex(out.getvalue(), r"(?m)^mesh  triposg +NOT usable")
        self.assertRegex(out.getvalue(), r"(?m)^image files +usable")

    def test_every_local_adapter_names_its_settings(self):
        for kind, table in (("mesh", gen.MESH), ("image", gen.IMAGE)):
            for name in table:
                self.assertTrue(doctor.needs(name, kind), (kind, name))


if __name__ == "__main__":
    unittest.main()
