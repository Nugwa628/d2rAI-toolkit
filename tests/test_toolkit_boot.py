"""Tests for templates/toolkit_boot.py: env and walk-up lookup, and the hand-off to toolkit_path.find_toolkit."""
from __future__ import annotations

import contextlib
import io
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "templates"))

import toolkit_boot as tb  # noqa: E402


def make_toolkit(d: Path) -> Path:
    (d / "modkit").mkdir(parents=True)
    (d / "tools").mkdir()
    # a real finder copy, so the pin check under test is the toolkit's own
    (d / "tools" / "toolkit_path.py").write_text((ROOT / "tools" / "toolkit_path.py").read_text(encoding="utf-8"),
                                                 encoding="utf-8")
    return d.resolve()


class ToolkitBootTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.tmp = Path(self._tmp.name).resolve()

    def test_env(self):
        tk = make_toolkit(self.tmp / "anywhere" / "tk")
        mod = self.tmp / "mod"
        mod.mkdir()
        self.assertEqual(tb.find_toolkit(mod, env={"D2R_TOOLKIT": str(tk)}), tk)

    def test_env_not_a_toolkit(self):
        with self.assertRaises(FileNotFoundError):
            tb.find_toolkit(self.tmp, env={"D2R_TOOLKIT": str(self.tmp / "nope")})

    def test_walk_up_from_worktree(self):
        tk = make_toolkit(self.tmp / "repos" / "d2rAI-toolkit")
        wt = self.tmp / "repos" / "mod" / ".claude" / "worktrees" / "w"
        wt.mkdir(parents=True)
        self.assertEqual(tb.find_toolkit(wt, env={}), tk)

    def test_no_modkit_dir(self):
        tk = make_toolkit(self.tmp / "repos" / "d2rAI-toolkit")
        (tk / "modkit").rmdir()
        with self.assertRaises(FileNotFoundError):
            tb.find_toolkit(self.tmp / "repos", env={})
        with self.assertRaises(FileNotFoundError):
            tb.find_toolkit(self.tmp, env={"D2R_TOOLKIT": str(tk)})

    def test_not_found(self):
        with self.assertRaises(FileNotFoundError):
            tb.find_toolkit(self.tmp, env={})

    def test_defers_to_find_toolkit_for_pin(self):
        tk = make_toolkit(self.tmp / "repos" / "d2rAI-toolkit")  # not a git checkout: pin cannot be verified
        mod = self.tmp / "repos" / "mod"
        mod.mkdir()
        (mod / ".git").mkdir()
        (mod / "toolkit.version").write_text("abcdef1\n", encoding="utf-8")
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            self.assertEqual(tb.find_toolkit(mod, strict=False, env={}), tk)  # warns only
        self.assertIn("warning:", err.getvalue())
        with self.assertRaises(Exception) as cm:  # the class belongs to the freshly imported finder
            tb.find_toolkit(mod, strict=True, env={})
        self.assertEqual(type(cm.exception).__name__, "PinMismatch")


if __name__ == "__main__":
    unittest.main()
