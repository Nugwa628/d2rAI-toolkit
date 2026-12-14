"""The deprecated old name hdkit (#463): imports, `python -m`, HDKIT_* variables, hdkit.toml and hdkit_site still work."""
import os
import subprocess
import sys
import tempfile
import importlib.util
import unittest
import warnings
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import assetkit  # noqa: E402
from assetkit import _compat, site  # noqa: E402

HAS_NUMPY = importlib.util.find_spec("numpy") is not None   # CI's default job has no numpy


class OldImports(unittest.TestCase):
    def test_same_module_objects(self):
        with warnings.catch_warnings():
            warnings.simplefilter("ignore", DeprecationWarning)
            import hdkit
            import hdkit.view.vfs
            from hdkit import store as old_store
            from hdkit.formats import dcc
        import assetkit.formats.dcc
        import assetkit.store
        import assetkit.view.vfs
        self.assertIs(hdkit, assetkit)
        self.assertIs(hdkit.view.vfs, assetkit.view.vfs)
        self.assertIs(sys.modules["hdkit.view.vfs"], assetkit.view.vfs)
        self.assertIs(old_store, assetkit.store)
        self.assertIs(dcc, assetkit.formats.dcc)

    def test_real_spec_kept(self):
        import importlib
        import importlib.resources
        import importlib.util
        with warnings.catch_warnings():
            warnings.simplefilter("ignore", DeprecationWarning)
            import hdkit.monster3d  # noqa: F401
            import hdkit.store  # noqa: F401
        import assetkit.monster3d
        import assetkit.store
        self.assertEqual(assetkit.store.__spec__.name, "assetkit.store")
        self.assertEqual(Path(importlib.util.find_spec("assetkit.store").origin), ROOT / "assetkit" / "store.py")
        self.assertIs(importlib.reload(assetkit.store), assetkit.store)
        self.assertEqual(Path(str(importlib.resources.files("assetkit.monster3d"))), ROOT / "assetkit" / "monster3d")

    def test_import_warns(self):
        r = subprocess.run([sys.executable, "-W", "always::DeprecationWarning", "-c", "import hdkit.site"],
                           cwd=ROOT, capture_output=True, text=True, timeout=120)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("hdkit is deprecated", r.stderr)


class OldMain(unittest.TestCase):
    def test_python_m(self):
        for pkg in ("view",) * HAS_NUMPY + ("fx", "fx.calib", "fx.lang", "maps", "monster3d", "signoff"):
            with self.subTest(pkg=pkg):
                r = subprocess.run([sys.executable, "-m", "hdkit." + pkg, "--help"], cwd=ROOT, capture_output=True,
                                   text=True, timeout=300)
                out = r.stdout + r.stderr
                self.assertNotIn("Traceback", out)
                self.assertIn("assetkit." + pkg, out)   # assetkit's own __main__ ran (its usage names the new module)

    def test_python_m_plain_module(self):
        for mod, want in (("memwatch", "--gb"),) + (("sprite3d.obj_npz", "Wavefront"),) * HAS_NUMPY:
            with self.subTest(mod=mod):
                r = subprocess.run([sys.executable, "-m", "hdkit." + mod, "--help"], cwd=ROOT, capture_output=True,
                                   text=True, timeout=300)
                self.assertNotIn("Traceback", r.stdout + r.stderr)
                self.assertIn(want, r.stdout + r.stderr)


class OldEnv(unittest.TestCase):
    def test_fallback(self):
        with warnings.catch_warnings(record=True) as w:
            warnings.simplefilter("always")
            self.assertEqual(_compat.env_get("ASSETKIT_X_T463", environ={"HDKIT_X_T463": "old"}), "old")
            self.assertEqual(_compat.env_get("ASSETKIT_X_T463", environ={"HDKIT_X_T463": "o", "ASSETKIT_X_T463": "n"}), "n")
            self.assertEqual(_compat.env_get("ASSETKIT_X_T463", "d", environ={}), "d")
            self.assertEqual(_compat.env_get("MODKIT_GAME", environ={"MODKIT_GAME": "g"}), "g")
        self.assertEqual(sum(issubclass(x.category, DeprecationWarning) for x in w), 1)   # warned once per name

    def test_site_reads_old_variable(self):
        with tempfile.TemporaryDirectory() as d, mock.patch.dict(os.environ, {"HDKIT_WORK": d}):
            os.environ.pop("ASSETKIT_WORK", None)
            self.assertEqual(Path(site.work_root()), Path(d))


class OldConfig(unittest.TestCase):
    def test_config_file_and_variable(self):
        with tempfile.TemporaryDirectory() as d:
            old, new = Path(d) / "hdkit.toml", Path(d) / "assetkit.toml"
            old.write_text("", encoding="utf-8")
            self.assertEqual(site.config_path(env={}, cwd=d), str(old))
            new.write_text("", encoding="utf-8")
            self.assertEqual(site.config_path(env={}, cwd=d), str(new))
            self.assertEqual(site.config_path(env={"HDKIT_CONFIG": "x.toml"}, cwd=d), "x.toml")
            self.assertEqual(site.config_path(env={"HDKIT_CONFIG": "x", "ASSETKIT_CONFIG": "y"}, cwd=d), "y")

    def test_site_adapter_and_work_folder(self):
        fake = type(sys)("hdkit_site")
        with mock.patch.dict(sys.modules, {"hdkit_site": fake}):
            self.assertIs(site.adapter(), fake)
        with tempfile.TemporaryDirectory() as d:
            new, old = Path(d) / "assetkit-work", Path(d) / "hdkit-work"
            self.assertEqual(_compat.legacy_dir(new, old), new)
            old.mkdir()
            self.assertEqual(_compat.legacy_dir(new, old), old)
            new.mkdir()
            self.assertEqual(_compat.legacy_dir(new, old), new)


if __name__ == "__main__":
    unittest.main()
