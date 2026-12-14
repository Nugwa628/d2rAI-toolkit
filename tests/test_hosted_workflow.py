"""The reusable hosted tier (.github/workflows/hosted-mod.yml) and its example keep the security and naming rules."""
from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys
import tempfile
import textwrap
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
FILES = [ROOT / ".github/workflows/hosted-mod.yml", ROOT / ".github/workflows/hosted-example.yml"]


class HostedWorkflowTests(unittest.TestCase):
    def test_least_privilege_and_no_secrets(self):
        for path in FILES:
            text = re.sub(r"(^|\s)#.*", "", path.read_text("utf-8"))  # comments may name what the code must not use
            with self.subTest(path.name):
                self.assertIn("\npermissions:\n  contents: read\n", text)
                for banned in ("self-hosted", "pull_request_target", "workflow_run", "runs-on: ${{ inputs", "secrets",
                               "cache:", "write"):
                    self.assertNotIn(banned, text)
                self.assertEqual(text.count("actions/checkout@"), text.count("persist-credentials: false"))

    def test_actions_pinned_by_sha(self):
        for path in FILES:
            for ref in re.findall(r"uses:\s*(\S+)", path.read_text("utf-8")):
                if not ref.startswith("./"):
                    self.assertRegex(ref, r"^[\w.-]+/[\w.-]+@[0-9a-f]{40}$")

    def test_jobs_are_named_as_the_hosted_tier(self):
        # a hosted check must never take the name of the parity gate or the self-hosted unit check
        text = FILES[0].read_text("utf-8")
        names = re.findall(r"^    name: (.+)$", text, re.M)
        self.assertEqual(len(names), 3)
        for name in names:
            self.assertTrue(name.startswith("hosted-"), name)
            self.assertIn("no game", name)
        self.assertEqual(re.findall(r"^  (\S+):$", text.split("\njobs:\n", 1)[1], re.M), ["hosted-pin", "hosted-python", "hosted-plugin"])
        # a failed hosted-pin must fail, not skip, the dependent jobs
        for job in ("hosted-python", "hosted-plugin"):
            section = text.split(f"\n  {job}:\n", 1)[1].split("\n  hosted-", 1)[0]
            self.assertIn("\n    if: ${{ !cancelled()", section)
            self.assertIn("    steps:\n      - name: pin job failed\n"
                          "        if: ${{ needs.hosted-pin.result != 'success' }}\n        run: exit 1\n", section)


def _bash() -> str | None:
    if sys.platform == "win32":  # System32's bash is WSL, not the runner's Git Bash
        git_bash = Path(os.environ.get("ProgramFiles", r"C:\Program Files")) / "Git/bin/bash.exe"
        return str(git_bash) if git_bash.is_file() else None
    return shutil.which("bash")


def _pin_script() -> str:
    """The hosted-pin job's `run:` block, as the runner sees it."""
    block = FILES[0].read_text("utf-8").split("id: pin\n", 1)[1].split("run: |\n", 1)[1]
    lines = []
    for line in block.splitlines():
        if line.strip() and not line.startswith(" " * 10):
            break
        lines.append(line)
    return textwrap.dedent("\n".join(lines)) + "\n"


SHA = "5c04e4c43883dd5b2f7edae28f1fa1e42481d217"


@unittest.skipUnless(_bash(), "bash not found")
class PinScriptTests(unittest.TestCase):
    def run_pin(self, content: bytes | None, ref: str = "") -> tuple[int, str]:
        with tempfile.TemporaryDirectory() as tmp:
            if content is not None:
                Path(tmp, "toolkit.version").write_bytes(content)
            Path(tmp, "pin.sh").write_text(_pin_script(), "utf-8", newline="\n")
            Path(tmp, "out").write_text("")
            env = dict(os.environ, REF=ref, GITHUB_OUTPUT="out")
            code = subprocess.run([_bash(), "pin.sh"], cwd=tmp, env=env, capture_output=True).returncode
            return code, Path(tmp, "out").read_text()

    def test_comment_then_full_sha(self):
        self.assertEqual(self.run_pin(f"# toolkit pin\n\n{SHA}\n".encode()), (0, f"ref={SHA}\n"))

    def test_crlf_and_bom(self):
        self.assertEqual(self.run_pin(f"\ufeff# pin\r\n\r\n{SHA}\r\n".encode()), (0, f"ref={SHA}\n"))

    def test_short_sha_fails(self):
        self.assertNotEqual(self.run_pin(f"{SHA[:12]}\n".encode())[0], 0)

    def test_missing_file_fails(self):
        self.assertNotEqual(self.run_pin(None)[0], 0)

    def test_short_input_ref_fails(self):
        self.assertNotEqual(self.run_pin(None, ref=SHA[:7])[0], 0)


if __name__ == "__main__":
    unittest.main()
