"""tools/docs_only.py: only pure docs changes skip the gate; configured gate inputs and mixed diffs run it."""
import io
import sys
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
from docs_only import docs_only, main  # noqa: E402

GATE = ("docs/deviations.md", "docs/deviations/*")
DOCS = ("*.md", "docs/*", "changelog.d/*")


class DocsOnly(unittest.TestCase):
    def test_ordinary_docs_diff(self):
        self.assertTrue(docs_only(["README.md", "docs/roadmap.md", "docs/img/x.png", "plugin/a/README.md"]))
        self.assertTrue(docs_only(["changelog.d/1-x.md", "changelog.d/1-x.txt"], DOCS, GATE))
        self.assertTrue(docs_only(["docs\\a.md", "Docs/B.MD"]))
        # near misses of a gate input are ordinary docs
        self.assertTrue(docs_only(["docs/deviations-notes.md", "docs/deviationsx/a.md"], DOCS, GATE))

    def test_configured_gate_input(self):
        for paths in (["docs/deviations.md"], ["docs/deviations/03-a.md"], ["docs/deviations/README.md"],
                      ["docs/deviations/_split.py"], ["Docs/Deviations/10-Gate.MD"], ["DOCS\\DEVIATIONS.MD"]):
            with self.subTest(paths):
                self.assertTrue(docs_only(paths))  # docs without the configuration
                self.assertFalse(docs_only(paths, DOCS, GATE))

    def test_mixed_diff(self):
        for paths in (["README.md", "tools/x.py"], ["docs/roadmap.md", "docs/deviations/09-rows.md"],
                      ["docs/x.txt", "files/data/x.txt"],  # a rename, as git diff --no-renames lists it
                      ["changelog.d/1-x.md", ".github/x.yml"]):
            with self.subTest(paths):
                self.assertFalse(docs_only(paths, DOCS, GATE))
        self.assertFalse(docs_only(["changelog.d/1-x.txt"]))  # not docs unless configured

    def test_empty_runs_the_gate(self):
        self.assertFalse(docs_only([]))
        self.assertFalse(docs_only(["", "  "]))

    def test_cli(self):
        def run(stdin, *argv):
            out = io.StringIO()
            with mock.patch("sys.stdin", io.StringIO(stdin)), redirect_stdout(out):
                main(list(argv))
            return out.getvalue().strip()

        self.assertEqual(run("docs/a.md\nchangelog.d/1.md\n"), "true")
        self.assertEqual(run("docs/deviations.md\n", "--gate-input", "docs/deviations.md"), "false")
        self.assertEqual(run("changelog.d/1.txt\n", "--docs", "changelog.d/*"), "true")
        self.assertEqual(run(""), "false")


if __name__ == "__main__":
    unittest.main()
