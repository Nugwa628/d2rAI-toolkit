"""Plugins linked to plugin_common build byte-identical from different checkout paths (project and toolkit alike).

Builds a one-file plugin twice with MSVC; skipped without Windows, cmake or the PluginSDK submodule."""
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CMAKE = shutil.which("cmake")
LISTS = """cmake_minimum_required(VERSION 3.29)
project(probe LANGUAGES CXX)
add_subdirectory("${TOOLKIT}/shared/plugin-common" plugin-common)
add_library(probe SHARED src/probe.cpp)
target_link_libraries(probe PRIVATE plugin_common)
set_property(TARGET probe PROPERTY MSVC_RUNTIME_LIBRARY "MultiThreaded")
"""
SOURCE = 'extern "C" __declspec(dllexport) const char* probe() { return __FILE__; }\n'


@unittest.skipUnless(sys.platform == "win32" and CMAKE, "needs Windows and cmake (MSVC)")
@unittest.skipUnless((ROOT / "third_party/PluginSDK/CMakeLists.txt").exists(), "PluginSDK submodule not initialised")
class ReproduciblePlugins(unittest.TestCase):
    def build(self, base: Path):
        toolkit, project = base / "toolkit", base / "project"
        for part in ("shared/plugin-common", "third_party/PluginSDK"):
            shutil.copytree(ROOT / part, toolkit / part, ignore=shutil.ignore_patterns("build", ".git"))
        (project / "src").mkdir(parents=True)
        (project / "CMakeLists.txt").write_text(LISTS, encoding="utf-8")
        (project / "src/probe.cpp").write_text(SOURCE, encoding="utf-8")
        for args in (["-S", str(project), "-B", str(project / "build"), "-A", "x64", f"-DTOOLKIT={toolkit.as_posix()}"],
                     ["--build", str(project / "build"), "--config", "Release", "--target", "probe"]):
            r = subprocess.run([CMAKE, *args], capture_output=True, text=True, errors="replace")
            self.assertEqual(r.returncode, 0, r.stdout[-3000:] + r.stderr[-3000:])
        return (project / "build/Release/probe.dll").read_bytes()

    def test_two_checkout_paths_give_the_same_dll(self):
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
            tmp = Path(tmp).resolve()
            a = self.build(tmp / "a")
            b = self.build(tmp / "a-much-longer-folder" / "b")
        self.assertNotIn(tmp.name.encode().lower(), a.lower(), "the checkout path is in the DLL")
        self.assertIn(rb"src\probe.cpp", a)  # __FILE__ keeps the part below the project
        self.assertEqual(a, b)


if __name__ == "__main__":
    unittest.main()
