"""Tests for the TRELLIS.2, Hunyuan3D and diffusers adapters and the benchmark scorer (mocked: no GPU, no weights)."""
from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

try:
    import numpy as np
except ImportError:
    raise unittest.SkipTest("numpy not installed")

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from assetkit.monster3d import gen  # noqa: E402
from assetkit.monster3d.gen import _subproc, image_diffusers, mesh_hunyuan21, mesh_hunyuan3d, mesh_trellis2  # noqa: E402


class ProviderTests(unittest.TestCase):
    def setUp(self):
        self.d = Path(tempfile.mkdtemp())
        self.py = sys.executable

    def test_registered(self):
        self.assertIn("trellis2", gen.MESH)
        self.assertIn("hunyuan3d", gen.MESH)
        self.assertIn("diffusers", gen.IMAGE)

    def test_trellis2_command(self):
        cfg = {k: str(self.d) for k in mesh_trellis2._KEYS}
        cmd = mesh_trellis2.command("i.png", 7, 9, "o.glb", cfg)
        self.assertEqual(cmd[-3:], ["o.glb", "7", "1024_cascade"])
        self.assertEqual([mesh_trellis2.pipeline_type(d) for d in (6, 7, 8, 9, 10)], ["512", "512", "1024", "1024_cascade", "1536_cascade"])
        with self.assertRaises(ValueError):
            mesh_trellis2.command("i.png", 7, 9, "o.glb", {})
        with self.assertRaises(FileNotFoundError):
            mesh_trellis2.command("i.png", 7, 9, "o.glb", {**cfg, "trellis2_dino": str(self.d / "none")})

    def test_hunyuan3d_command(self):
        cfg = {k: str(self.d) for k in mesh_hunyuan3d._KEYS}
        self.assertEqual(mesh_hunyuan3d.command("i.png", 3, 8, "o.glb", cfg)[-2:], ["3", "320"])
        self.assertEqual([mesh_hunyuan3d.resolution(d) for d in (7, 8, 9)], [256, 320, 384])
        with self.assertRaises(ValueError):
            mesh_hunyuan3d.command("i.png", 3, 8, "o.glb", {})

    def test_hunyuan21_command(self):
        self.assertIn("hunyuan21", gen.MESH)
        cfg = {k: str(self.d) for k in mesh_hunyuan21._KEYS}
        self.assertEqual(mesh_hunyuan21.command("i.png", 3, 10, "o.glb", cfg)[-2:], ["3", "512"])
        self.assertEqual([mesh_hunyuan21.resolution(d) for d in (7, 8, 9, 10)], [256, 320, 384, 512])
        with self.assertRaises(ValueError):
            mesh_hunyuan21.command("i.png", 3, 8, "o.glb", {})

    def test_diffusers_command_refs_in_order(self):
        cfg = {k: str(self.d) for k in image_diffusers._KEYS}
        cmd = image_diffusers.command("a prompt", 5, 512, "o.png", ["init.png", "r.png"], cfg)
        self.assertEqual(cmd[-6:], ["o.png", "5", "512", "a prompt", "init.png", "r.png"])
        with self.assertRaises(ValueError):
            image_diffusers.command("p", 1, 64, "o.png", [], {})

    def test_subproc_retries_out_of_memory_then_succeeds(self):
        out = self.d / "o.glb"
        calls = []

        def fake(cmd, **kw):
            calls.append(cmd)
            if len(calls) == 1:
                return mock.Mock(returncode=1, stdout="", stderr="CUDA out of memory")
            out.write_bytes(b"glb")
            return mock.Mock(returncode=0, stdout="ok\n", stderr="")
        with mock.patch.object(_subproc.subprocess, "run", fake), mock.patch.object(_subproc.time, "sleep"):
            self.assertEqual(_subproc.run("x", ["c"], out), out)
        self.assertEqual(len(calls), 2)

    def test_subproc_other_failure_raises_at_once(self):
        with mock.patch.object(_subproc.subprocess, "run", return_value=mock.Mock(returncode=1, stdout="", stderr="boom")):
            with self.assertRaises(RuntimeError):
                _subproc.run("x", ["c"], self.d / "none.glb")

    def test_bench_projection_and_axes(self):
        from assetkit.monster3d.gen import bench
        v = np.array([[0, 0, 0], [1, 0, 0], [0, 0, 1], [0, 1, 0]], float)   # y-up glTF tetra
        f = np.array([[0, 1, 2], [0, 1, 3], [0, 2, 3], [1, 2, 3]])
        z = bench.to_z_up(v, "y")
        self.assertTrue(np.allclose(z[3], [0, 0, 1]))   # glTF up (y) becomes z
        for axis in ("front", "side"):
            self.assertGreater(np.asarray(bench.project(z, f, axis, 64))[..., 3].sum(), 0)


if __name__ == "__main__":
    unittest.main()
