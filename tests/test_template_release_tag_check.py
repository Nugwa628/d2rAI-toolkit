"""templates/workflows/release.yml: the tag check must survive Windows PowerShell 5.1 (a missing tag is the normal case)."""
from __future__ import annotations

import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


class TemplateReleaseTagCheckTests(unittest.TestCase):
    def test_the_tag_lookup_runs_with_continue_and_reads_the_exit_code_after(self):
        text = (ROOT / "templates/workflows/release.yml").read_text("utf-8").replace("\r\n", "\n")
        steps = [r"\$ErrorActionPreference = 'Continue'", r'\$out = gh api "repos/[^\n]*git/ref/tags[^\n]*2>&1 \| Out-String',
                 r"\$code = \$LASTEXITCODE", r"\$ErrorActionPreference = 'Stop'", r"if \(\$code -eq 0\) \{ throw[^\n]*",
                 r"#[^\n]*", r"if \(\$out -notmatch 'HTTP 404'\) \{ throw"]   # a failed lookup refuses, like a tag
        self.assertRegex(text, r"\n\s*".join(steps))

    def test_an_existing_tag_points_to_recovery_never_to_a_bump(self):
        text = (ROOT / "templates/workflows/release.yml").read_text("utf-8")
        refusal = re.search(r'if \(\$code -eq 0\) \{ throw "([^"]*)"', text).group(1)
        self.assertIn("never bump the version", refusal)
        self.assertIn("maintainer release doc", refusal)

    def test_dry_run_skips_publish_and_only_dispatch_or_push_on_the_release_branch_runs(self):
        text = (ROOT / "templates/workflows/release.yml").read_text("utf-8").replace("\r\n", "\n")
        events = "(github.event_name == 'workflow_dispatch' || github.event_name == 'push')"
        self.assertEqual(len(re.findall(r"dry_run:\n(?:\s+\w+: .*\n)*?\s+default: true", text)), 2)  # dispatch, call
        self.assertIn(f"\n  publish:\n    needs: build\n    if: ${{{{ format('{{0}}', inputs.dry_run) == 'false' && {events} }}}}\n", text)
        self.assertIn("if: github.ref == format('refs/heads/{0}', vars.RELEASE_BRANCH || "
                      f"github.event.repository.default_branch) && {events}\n", text)


if __name__ == "__main__":
    unittest.main()
