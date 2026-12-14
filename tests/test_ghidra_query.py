"""tools/ghidra_query.ps1 picks its project from config, on any root (#34, #350). A stub analyzeHeadless.bat in a temp
folder echoes its arguments as a script output line; no Ghidra, no real work folder."""
import json
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "tools" / "ghidra_query.ps1"
POWERSHELL = (shutil.which("powershell") or shutil.which("pwsh")) if os.name == "nt" else None


@unittest.skipUnless(POWERSHELL, "ghidra_query.ps1 is Windows-only and needs PowerShell")
class GhidraQueryConfigTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(lambda: shutil.rmtree(self.tmp, ignore_errors=True))
        self.ghidra = self.tmp / "ghidra stub"
        (self.ghidra / "support").mkdir(parents=True)
        (self.ghidra / "support" / "analyzeHeadless.bat").write_text("@echo Stub.java^> %*\r\n")
        self.work = self.tmp / "re [work]"   # brackets are wildcards to PowerShell paths without -LiteralPath
        (self.work / "mine").mkdir(parents=True)
        (self.work / "mine" / "Mine.gpr").write_text("")
        self.projects = self.work / "projects.json"
        self.projects.write_text(json.dumps({"mine": {"gpr": "mine/Mine.gpr", "program": "Game.dll"}}))

    def run_query(self, *extra):
        env = {**os.environ, "MODKIT_GHIDRA_PROJECTS": str(self.projects)}
        return subprocess.run(
            [POWERSHELL, "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(SCRIPT), "Q.java",
             "-Ghidra", str(self.ghidra), "-Work", str(self.work), "-Log", str(self.tmp / "q.log"), *extra],
            capture_output=True, text=True, env=env)

    def test_named_project_resolves_relative_to_the_work_folder(self):
        r = self.run_query("-Project", "MINE")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn(str(self.work / "mine"), r.stdout)
        self.assertIn('"Mine" -process "Game.dll"', r.stdout)

    def test_unknown_project_is_an_error(self):
        r = self.run_query("-Project", "nope")
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("not listed", r.stdout + r.stderr)

    def test_output_directory_uses_work_even_with_inherited_output(self):
        (self.ghidra / "support" / "analyzeHeadless.bat").write_text(
            '@echo Stub.java^> OUTPUT=%MODKIT_GHIDRA_OUT%\r\n')
        from unittest.mock import patch
        with patch.dict(os.environ, {"MODKIT_GHIDRA_OUT": str(self.tmp / "other run")}):
            r = self.run_query("-Project", "mine")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("OUTPUT=" + str(self.work / "decomp"), r.stdout)
        self.assertNotIn(str(self.tmp / "other run"), r.stdout)


if __name__ == "__main__":
    unittest.main()
