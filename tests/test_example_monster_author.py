"""examples/monster_author/leoric: every script says what it does and whether it is general (two comment lines), and
none carries a machine path (#561)."""
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1] / "examples" / "monster_author" / "leoric"


class ReferenceRun(unittest.TestCase):
    def scripts(self):
        return sorted(p for p in ROOT.rglob("*") if p.suffix in (".py", ".sh"))

    def test_every_script_has_the_two_line_header(self):
        self.assertTrue(self.scripts())
        for p in self.scripts():
            lines = p.read_text(encoding="utf-8").splitlines()
            if lines[0].startswith("#!"):
                lines = lines[1:]
            with self.subTest(p.relative_to(ROOT).as_posix()):
                self.assertTrue(lines[0].startswith("# ") and lines[1].startswith("# "))
                self.assertRegex(lines[1], r"General|Leoric|Superseded")

    def test_no_machine_paths(self):
        for p in ROOT.rglob("*"):
            if p.is_file():
                with self.subTest(p.relative_to(ROOT).as_posix()):
                    self.assertIsNone(re.search(r"\b[A-Za-z]:[/\\]|/c/|/Users/", p.read_text(encoding="utf-8")))

    def test_walkthrough_names_every_script(self):
        page = (ROOT / "README.md").read_text(encoding="utf-8")
        for p in self.scripts():
            with self.subTest(p.name):
                self.assertIn(p.name, page)


if __name__ == "__main__":
    unittest.main()
