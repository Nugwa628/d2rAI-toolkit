"""The plugin's SessionStart stale-branch hook: warns only when HEAD lacks origin/<development branch> (or, with a
development branch other than main, is on or built from main), silent otherwise."""
import json
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
HOOK = ROOT / "hooks" / "stale_branch.sh"
GIT = ["git", "-c", "user.name=t", "-c", "user.email=t@example.invalid"]


def run(args, cwd):
    return subprocess.run(args, cwd=cwd, capture_output=True, text=True, check=True)


class HooksJson(unittest.TestCase):
    def test_registers_the_script_on_session_start(self):
        data = json.loads((ROOT / "hooks" / "hooks.json").read_text(encoding="utf-8"))
        cmd = data["hooks"]["SessionStart"][0]["hooks"][0]["command"]
        self.assertIn("${CLAUDE_PLUGIN_ROOT}/hooks/stale_branch.sh", cmd)
        self.assertTrue(HOOK.is_file())


@unittest.skipUnless(shutil.which("sh") and shutil.which("git"), "needs sh and git")
class StaleBranchHook(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="stale-hook-")
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.env = dict(os.environ, D2R_STALE_NO_FETCH="1")

    def hook(self, cwd):
        r = subprocess.run(["sh", str(HOOK)], cwd=cwd, capture_output=True, text=True, env=self.env)
        self.assertEqual(r.returncode, 0, r.stderr)
        return r.stdout

    def repo(self):
        origin = Path(self.tmp, "origin.git")
        clone = Path(self.tmp, "clone")
        run(["git", "init", "-q", "--bare", "-b", "main", str(origin)], self.tmp)
        run(["git", "clone", "-q", str(origin), str(clone)], self.tmp)
        run(GIT + ["commit", "-q", "--allow-empty", "-m", "base"], clone)
        run(["git", "branch", "-M", "main"], clone)
        run(["git", "push", "-q", "-u", "origin", "main"], clone)
        return clone

    def test_silent_outside_a_repo(self):
        plain = Path(self.tmp, "plain")
        plain.mkdir()
        self.assertEqual(self.hook(plain), "")

    def test_silent_without_origin_main(self):
        solo = Path(self.tmp, "solo")
        solo.mkdir()
        run(["git", "init", "-q"], solo)
        self.assertEqual(self.hook(solo), "")

    def test_silent_when_current(self):
        clone = self.repo()
        self.assertEqual(self.hook(clone), "")
        run(GIT + ["commit", "-q", "--allow-empty", "-m", "ahead"], clone)
        self.assertEqual(self.hook(clone), "")

    def test_warns_when_origin_main_moved_on(self):
        clone = self.repo()
        run(["git", "checkout", "-q", "-b", "lane/x"], clone)
        run(GIT + ["commit", "-q", "--allow-empty", "-m", "lane work"], clone)
        run(["git", "checkout", "-q", "main"], clone)
        run(GIT + ["commit", "-q", "--allow-empty", "-m", "newer main"], clone)
        run(["git", "push", "-q", "origin", "main"], clone)
        run(["git", "checkout", "-q", "lane/x"], clone)
        out = self.hook(clone)
        self.assertIn("WARNING", out)
        self.assertIn("does not contain origin/main", out)

    def test_fetch_path_refreshes_origin_main_and_warns(self):
        clone = self.repo()
        other = Path(self.tmp, "other")
        run(["git", "clone", "-q", str(Path(self.tmp, "origin.git")), str(other)], self.tmp)
        run(GIT + ["commit", "-q", "--allow-empty", "-m", "newer main"], other)
        run(["git", "push", "-q", "origin", "main"], other)
        self.env.pop("D2R_STALE_NO_FETCH")
        out = self.hook(clone)
        self.assertIn("WARNING", out)
        self.assertIn("does not contain origin/main", out)

    def next_repo(self):
        """A clone whose .d2r-project.toml names next; main then gains a promotion commit next lacks."""
        clone = self.repo()
        Path(clone, ".d2r-project.toml").write_text('[project]\nrepo = "o/r"\ndefault_branch = "next"\n', encoding="utf-8")
        run(["git", "add", ".d2r-project.toml"], clone)
        run(GIT + ["commit", "-q", "-m", "config"], clone)
        run(["git", "push", "-q", "origin", "main", "main:next"], clone)
        run(["git", "fetch", "-q", "origin"], clone)
        return clone

    def test_reads_the_development_branch(self):
        clone = self.next_repo()
        run(["git", "checkout", "-q", "-b", "ticket/1-x", "origin/next"], clone)
        self.assertEqual(self.hook(clone), "")
        run(GIT + ["commit", "-q", "--allow-empty", "-m", "newer next"], clone)
        run(["git", "push", "-q", "origin", "HEAD:next"], clone)
        run(["git", "reset", "-q", "--hard", "HEAD~1"], clone)
        out = self.hook(clone)
        self.assertIn("does not contain origin/next", out)

    def test_warns_on_main_or_a_branch_from_main(self):
        clone = self.next_repo()
        self.assertIn("this checkout is on main", self.hook(clone))
        run(GIT + ["commit", "-q", "--allow-empty", "-m", "promotion"], clone)
        run(["git", "push", "-q", "origin", "main"], clone)
        run(["git", "checkout", "-q", "-b", "ticket/2-y"], clone)
        self.assertIn("built on origin/main, not origin/next", self.hook(clone))
        run(["git", "checkout", "-q", "-b", "hotfix/3-z", "origin/main"], clone)
        self.assertEqual(self.hook(clone), "")


if __name__ == "__main__":
    unittest.main()
