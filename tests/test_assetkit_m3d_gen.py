"""Tests for assetkit.monster3d.gen: adapter selection and argument checks (no GPU, no weights)."""
from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from assetkit.monster3d import gen  # noqa: E402
from assetkit.monster3d.gen import mesh_triposg  # noqa: E402


try:
    import PIL  # noqa: F401
except ImportError:
    PIL = None
NEEDS_PIL = unittest.skipIf(PIL is None, "no Pillow")


class GenTests(unittest.TestCase):
    def setUp(self):
        self.d = Path(tempfile.mkdtemp())
        try:
            from PIL import Image
            Image.new("RGB", (40, 20), (10, 20, 30)).save(self.d / "a.png")
        except ImportError:   # most cases only need the file to exist
            (self.d / "a.png").write_bytes(b"x")

    def test_quality(self):
        self.assertEqual(gen.octree_depth("high"), 9)
        self.assertEqual(gen.octree_depth(8), 8)
        with self.assertRaises(ValueError):
            gen.octree_depth("ultra")
        with self.assertRaises(ValueError):
            gen.octree_depth(3)

    def test_mesh_provenance_names_adapter_and_licence(self):
        self.assertEqual(gen.mesh_provenance(None, {})["adapter"], "trellis2")
        for name in gen.MESH:
            p = gen.mesh_provenance(name, {})
            self.assertEqual(p["adapter"], name)
            self.assertNotEqual(p["licence"], "unknown")
        self.assertIn("not valid in the EU, UK or South Korea", gen.mesh_provenance(None, {"mesh": "hunyuan21"})["licence"])

    def test_unknown_adapter(self):
        with self.assertRaises(ValueError):
            gen.generate_image("a", out_png=self.d / "o.png", adapter="nope", cfg={})
        with self.assertRaises(ValueError):
            gen.generate_mesh(self.d / "a.png", out_glb=self.d / "o.glb", adapter="nope", cfg={})

    def test_mesh_arguments(self):
        with self.assertRaises(FileNotFoundError):
            gen.generate_mesh(self.d / "none.png", out_glb=self.d / "o.glb", cfg={})
        with self.assertRaises(ValueError):
            gen.generate_mesh(self.d / "a.png", out_glb=self.d / "o.obj", cfg={})
        with self.assertRaises(ValueError):   # trellis2 is the default adapter but not configured
            gen.generate_mesh(self.d / "a.png", out_glb=self.d / "o.glb", cfg={})

    def test_triposg_command(self):
        cfg = {"triposg_python": sys.executable, "triposg_repo": str(self.d), "triposg_weights": "w"}
        cmd = mesh_triposg.command("i.png", 7, 9, "o.glb", cfg)
        self.assertEqual(cmd[-2:], ["7", "9"])

    def test_image_arguments(self):
        with self.assertRaises(ValueError):
            gen.generate_image(" ", out_png=self.d / "o.png", cfg={})
        with self.assertRaises(ValueError):
            gen.generate_image("a", size=8, out_png=self.d / "o.png", cfg={})
        with self.assertRaises(FileNotFoundError):
            gen.generate_image("a", init_image=self.d / "x.png", out_png=self.d / "o.png", cfg={})

    @NEEDS_PIL
    def test_files_adapter(self):
        from PIL import Image
        out = gen.generate_image("a", size=64, out_png=self.d / "o.png", adapter="files", cfg={"files_dir": str(self.d)})
        self.assertEqual(Image.open(out).size, (64, 64))
        with self.assertRaises(FileNotFoundError):
            gen.generate_image("zzz", out_png=self.d / "o.png", adapter="files", cfg={})

    @NEEDS_PIL
    def test_codex_blocker_and_run(self):
        import json
        from unittest import mock
        from assetkit.monster3d.gen import image_codex as ic
        P = mock.Mock
        out = self.d / "c.png"
        with mock.patch.object(ic.shutil, "which", return_value=None):
            with self.assertRaises(ic.CodexBlocker):
                gen.generate_image("a", out_png=out, cfg={})

        def fake(args, **kw):
            if args[1] == "login":
                return P(returncode=0, stdout="Logged in using ChatGPT", stderr="")
            if args[1] == "features":
                return P(returncode=0, stdout="image_generation   stable   true\n", stderr="")
            self.assertNotIn("OPENAI_API_KEY", kw["env"])
            self.assertNotIn("CODEX_API_KEY", kw["env"])
            self.assertEqual(args[-1], "-")
            self.assertFalse(out.exists())   # stale image removed before the run
            self.assertIn("-i", args)
            if self.made:
                from PIL import Image
                Image.new("RGB", (self.px, self.px)).save(out)
            return P(returncode=0, stderr="", stdout='{"type":"thread.started","thread_id":"T1"}\n')
        with mock.patch.object(ic, "_run", fake), mock.patch.dict("os.environ", {"OPENAI_API_KEY": "x", "CODEX_API_KEY": "y"}):
            self.made, self.px = False, 512
            out.write_bytes(b"stale")
            (self.d / "c.png.json").write_text("{}")
            with self.assertRaises(ic.CodexBlocker):   # no image returned
                gen.generate_image("a", out_png=out, refs=[self.d / "a.png"], cfg={"codex": "codex"})
            self.made, self.px = True, 8
            with self.assertRaises(ic.CodexBlocker):   # too small
                gen.generate_image("a", size=512, out_png=out, refs=[self.d / "a.png"], cfg={"codex": "codex"})
            self.px = 512
            gen.generate_image("a", out_png=out, refs=[self.d / "a.png"], cfg={"codex": "codex"})
        prov = json.loads((self.d / "c.png.json").read_text())
        self.assertEqual(prov["thread_id"], "T1")
        self.assertEqual(len(prov["sha256"]), 64)


if __name__ == "__main__":
    unittest.main()
