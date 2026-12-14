"""tools/layout_ratchet.py: Markdown size/line, dangling path, docs-index rules, and baseline compare/prune."""
import hashlib
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
import layout_ratchet as lr  # noqa: E402


class LayoutRatchetTests(unittest.TestCase):
    def test_markdown_size_and_line_caps_with_exemptions(self):
        long = {k: k.encode() * (lr.MD_MAX_LINE // len(k) + 1) for k in ("gate", "other", "kept", "added", "gone")}
        h = lambda f, k: f"{f}: {hashlib.sha1(long[k]).hexdigest()[:12]}"  # noqa: E731
        fake = {
            "docs/ok.md": b"short\n",
            "docs/big.md": b"short line\n" * (lr.MD_MAX_BYTES // 11 + 1),
            "docs/wide.md": b"y" * (lr.MD_MAX_LINE + 1) + b"\n" + long["kept"] + b"\n" + long["added"] + b"\n" + long["kept"] + b"\n",
            "docs/exempt.md": b"## Gate\n" + long["gate"] + b"\n" * (lr.MD_MAX_BYTES + 1),
            "docs/other.md": b"## Gate\n" + long["other"] + b"\n",
            "files/skipped.md": b"z" * (lr.MD_MAX_BYTES + 1),
        }
        files = list(fake)
        over = lr.oversized_markdown(files, fake.__getitem__, skip_prefixes=("files/",), exempt={"docs/exempt.md"})
        wide = lr.long_markdown_lines(files, fake.__getitem__, skip_prefixes=("files/",), exempt={"docs/exempt.md"})
        self.assertEqual(over, ["docs/big.md"])
        self.assertEqual(wide, sorted([
            h("docs/other.md", "other"),
            h("docs/wide.md", "added"),
            h("docs/wide.md", "kept"),
            h("docs/wide.md", "kept") + " #2",
            f"docs/wide.md: {hashlib.sha1(b'y' * (lr.MD_MAX_LINE + 1)).hexdigest()[:12]}",
        ]))

    def test_dangling_paths_foreign_repos_and_exemptions(self):
        fake = {
            "docs/ok.md": (
                b"see tools/helper.py and toolkit `tools/elsewhere.py`, then tools/gone2.py\n"
                b"The toolkit validates `files/data/missing2.txt` in this repo.\n"
                b"Documented in external-tools: `docs/a/x.md` and `docs/a/y.md`.\n"
                b"- `tools/pad.py` (test-harness#4) presses buttons.\n"
                b"- tools/gone3.py is ours; see test-harness#4 for pads.\n"
                b"- generated output at plugin/build/out.dll and tools/<name>.py\n"
            ),
            "tools/helper.py": (
                b"def run_check():\n    pass\n"
                b"# tools/gone.py tools/NAME tools/batch_ tools/helpe\n"
                b"# tools/helper.ps1 tools/helper.run_check tools/helper.nothing\n"
                b"# reads files/data/missing.txt\n"
            ),
            "tools/batch_stage.py": b"",
            "plugin/mod/x.cpp": b"// tests/x_check.cpp\n",
            "plugin/tests/x_check.cpp": b"",
            "CHANGELOG.md": b"removed tools/old_script.py\n",
            "docs/research/note.md": b"see tools/untracked.py\n",
        }
        found = lr.dangling_paths(
            list(fake),
            fake.__getitem__,
            root_folders=("tools", "plugin", "docs", "tests", "files"),
            foreign_repos=(r"d2rAI-toolkit", r"\btoolkit", r"external-tools", r"test-harness"),
            allowed_missing=("plugin/build",),
            skip_sources=("files/", "docs/research/"),
            skip_files=("CHANGELOG.md",),
            relative_prefixes=("plugin/",),
        )
        self.assertEqual(found, [
            "docs/ok.md: files/data/missing2.txt",
            "docs/ok.md: tools/gone2.py",
            "docs/ok.md: tools/gone3.py",
            "tools/helper.py: files/data/missing.txt",
            "tools/helper.py: tools/gone.py",
            "tools/helper.py: tools/helpe",
            "tools/helper.py: tools/helper.nothing",
            "tools/helper.py: tools/helper.ps1",
        ])

    def test_dangling_paths_empty_root_folders(self):
        self.assertEqual(lr.dangling_paths(["docs/a.md"], lambda _: b"tools/x.py", root_folders=()), [])

    def test_unindexed_docs(self):
        fake = {
            "docs/README.md": (
                b"[ok](ok.md) [agents](agents/) [sub](sub/guide.md)[wide](wide.md) prose.md agents/ci.md\n"
                b"`[CI](code.md)` ![img](image.md)\n```\n[F](fenced.md)\n```\n[open](unclosed.md\n"
                b"[a](borrow.md [b](agents/y.md) and [c](stray.md some text) end) [t](titled.md \"T\")\n"
                b"[a](<split.md\n\ny>)\n[p](a_(b).md#c(d)) [s](<x y.md>)\n"
            ),
            "docs/ok.md": b"",
            "docs/sub/guide.md": b"",
            "docs/wide.md": b"",
            "docs/prose.md": b"",
            "docs/agents/ci.md": b"",
            "docs/code.md": b"",
            "docs/image.md": b"",
            "docs/fenced.md": b"",
            "docs/unclosed.md": b"",
            "docs/borrow.md": b"",
            "docs/stray.md": b"",
            "docs/agents/y.md": b"",
            "docs/titled.md": b"",
            "docs/split.md": b"",
            "docs/a_(b).md": b"",
            "docs/x y.md": b"",
            "docs/research/exp.md": b"",
            "docs/adr/0001.md": b"",
        }
        found = lr.unindexed_docs(
            list(fake),
            fake.__getitem__,
            index_path="docs/README.md",
            docs_dir="docs/",
            skip_prefixes=("docs/research/", "docs/adr/"),
        )
        self.assertEqual(found, [
            "docs/agents/ci.md",
            "docs/borrow.md",
            "docs/code.md",
            "docs/fenced.md",
            "docs/image.md",
            "docs/prose.md",
            "docs/split.md",
            "docs/stray.md",
            "docs/unclosed.md",
        ])

    def test_markdown_links(self):
        cases = {
            "[CI]( agents/ci.md )": ["agents/ci.md"],
            "[CI](agents/ci.md )": ["agents/ci.md"],
            "[CI](agents/ci(v2(old)).md)": ["agents/ci(v2(old)).md"],
            "[CI](agents/ci.md#item(v2(old)))": ["agents/ci.md#item(v2(old))"],
            "[l](<x y.md>)": ["x y.md"],
            "[l](esc\\(.md)": ["esc(.md"],
            "[l](t.md \"T\") [m](u.md 'U') [n](v.md (V))": ["t.md", "u.md", "v.md"],
            "[l](\nnl.md\n)": ["nl.md"],
            "[l]() [m](<>)": ["", ""],
            "[l](\n\nblank.md)": [],
            "[l](<a\nb.md>)": [],
            "[l](<a.md\n\ny>)": [],
            "[l](<a.md": [],
            "[l](foo(and(bar))": [],
            "[l](a b.md)": [],
            "[l](a.md text) end)": [],
            "[l](t.md \"T\n\nU\")": [],
            "![i](img.md) \\[l](esc.md)": [],
            "[l](a.md [m](b.md)": ["b.md"],
        }
        for text, want in cases.items():
            with self.subTest(text=text):
                self.assertEqual(lr.markdown_links(text), want)

    def test_compare_and_prune(self):
        found = {
            "oversized_markdown": ["docs/big.md"],
            "unindexed_docs": ["docs/kept.md", "docs/new.md"],
        }
        known = {
            "oversized_markdown": ["docs/fixed.md"],
            "unindexed_docs": ["docs/kept.md", "docs/gone.md"],
        }
        new, fixed = lr.compare(found, known)
        self.assertEqual(new, {"oversized_markdown": ["docs/big.md"], "unindexed_docs": ["docs/new.md"]})
        self.assertEqual(fixed, {"oversized_markdown": ["docs/fixed.md"], "unindexed_docs": ["docs/gone.md"]})

        with tempfile.TemporaryDirectory() as td:
            bp = Path(td) / "layout_baseline.json"
            bp.write_text(json.dumps(known, indent=1) + "\n", encoding="utf-8")
            kept = lr.prune_file(bp, found)
            self.assertEqual(kept, {"oversized_markdown": [], "unindexed_docs": ["docs/kept.md"]})
            self.assertEqual(json.loads(bp.read_text(encoding="utf-8")), kept)

    def test_scan_and_read_blob_crlf(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            subprocess.run(["git", "init", "-q"], cwd=root, check=True)
            (root / "docs").mkdir()
            (root / "docs" / "README.md").write_bytes(b"[ok](ok.md)\r\n")
            (root / "docs" / "ok.md").write_bytes(b"hello\r\n")
            (root / "docs" / "extra.md").write_bytes(b"a" * 30 + b"\r\n")
            subprocess.run(["git", "add", "."], cwd=root, check=True)

            rules = {
                "oversized": lambda files, read: lr.oversized_markdown(files, read, max_bytes=20),
                "unindexed": lambda files, read: lr.unindexed_docs(files, read),
            }
            result = lr.scan(root, rules)
            self.assertEqual(result, {
                "oversized": ["docs/extra.md"],
                "unindexed": ["docs/extra.md"],
            })
            self.assertEqual(lr.read_blob(root, "docs/ok.md"), b"hello\n")


if __name__ == "__main__":
    unittest.main()
