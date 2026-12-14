"""tools/ci_runner_guard.ps1: a self-hosted runner builds only trusted runs of its allowed repositories."""
import json
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

GUARD = Path(__file__).resolve().parents[1] / "tools" / "ci_runner_guard.ps1"
REPO = "maintainer/mod"
SHELL = shutil.which("powershell") or shutil.which("pwsh")


@unittest.skipUnless(SHELL, "needs PowerShell")
class RunnerGuard(unittest.TestCase):
    def run_guard(self, repo, event, head=None, args=("-Repos", REPO), repos_file=None):
        """Run an installed copy of the hook (as the runner does: no arguments unless given)."""
        with tempfile.TemporaryDirectory() as tmp:
            hook = Path(tmp, "hook", "ci_runner_guard.ps1")
            hook.parent.mkdir()
            shutil.copy(GUARD, hook)
            if repos_file is not None:
                Path(hook.parent, "ci_runner_guard.repos").write_text(repos_file, "utf-8")
            payload = Path(tmp, "event.json")
            if head is not None:
                payload.write_text(json.dumps({"pull_request": {"head": {"repo": {"full_name": head}}}}), "utf-8")
            env = dict(os.environ, GITHUB_REPOSITORY=repo, GITHUB_EVENT_NAME=event, GITHUB_EVENT_PATH=str(payload))
            r = subprocess.run([SHELL, "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(hook), *args],
                               env=env, capture_output=True, text=True, timeout=60)
            return r.returncode, r.stdout

    def test_allows_trusted_runs(self):
        for event in ("push", "workflow_dispatch"):
            self.assertEqual(self.run_guard(REPO, event)[0], 0, event)
        self.assertEqual(self.run_guard(REPO, "pull_request", REPO)[0], 0)

    def test_refuses_untrusted_events_and_forks(self):
        for case in ((REPO, "pull_request", "someone/mod"),
                     (REPO, "pull_request", None),  # no payload: fail closed
                     (REPO, "pull_request", ""),
                     # malformed head names: an array of matches must not pass the comparison
                     (REPO, "pull_request", [REPO]),
                     (REPO, "pull_request", [REPO, REPO]),
                     (REPO, "pull_request", {"full_name": REPO}),
                     (REPO, "pull_request", 7),
                     (REPO, "pull_request", True),
                     (REPO, "pull_request", REPO + "/x"),
                     (REPO, "pull_request", " " + REPO),
                     (REPO, "pull_request_target", REPO),
                     (REPO, "workflow_run"),
                     (REPO, "issue_comment"),
                     (REPO, ""),
                     ("someone/mod", "push"),
                     ("", "push")):
            code, out = self.run_guard(*case)
            self.assertEqual(code, 1, case)
            self.assertIn("::error::runner guard:", out)

    def test_unreadable_payload_fails_closed(self):
        with tempfile.TemporaryDirectory() as tmp:
            bad = Path(tmp, "event.json")
            bad.write_text("{not json", "utf-8")
            env = dict(os.environ, GITHUB_REPOSITORY=REPO, GITHUB_EVENT_NAME="pull_request", GITHUB_EVENT_PATH=str(bad))
            r = subprocess.run([SHELL, "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(GUARD), "-Repos", REPO],
                               env=env, capture_output=True, text=True, timeout=60)
        self.assertEqual(r.returncode, 1)
        self.assertIn("no readable event payload", r.stdout)

    def test_repos_file_beside_the_hook(self):
        listing = f"# allowed\n{REPO}  # the mod\n\nother/mod\n"
        self.assertEqual(self.run_guard(REPO, "push", args=(), repos_file=listing)[0], 0)
        self.assertEqual(self.run_guard("other/mod", "push", args=(), repos_file=listing)[0], 0)
        self.assertEqual(self.run_guard("someone/mod", "push", args=(), repos_file=listing)[0], 1)

    def test_no_allowed_list_fails_closed(self):
        for repos_file in (None, "", "# nothing\n\n"):
            code, out = self.run_guard(REPO, "push", args=(), repos_file=repos_file)
            self.assertEqual(code, 1, repr(repos_file))
            self.assertIn("no allowed repositories configured", out)


if __name__ == "__main__":
    unittest.main()
