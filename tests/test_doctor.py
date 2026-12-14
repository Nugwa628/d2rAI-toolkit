"""tools/doctor.py: a clean setup and its rerun in temp folders, with no game install (compile-only work)."""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
GIT_ENV = {"GIT_CONFIG_COUNT": "3", "GIT_CONFIG_KEY_0": "protocol.file.allow", "GIT_CONFIG_VALUE_0": "always",
           "GIT_CONFIG_KEY_1": "user.name", "GIT_CONFIG_VALUE_1": "t",
           "GIT_CONFIG_KEY_2": "user.email", "GIT_CONFIG_VALUE_2": "t@users.noreply.github.com"}


@unittest.skipUnless(shutil.which("git"), "needs git")
class DoctorTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.tmp = Path(self._tmp.name).resolve()
        keep = {k: v for k, v in os.environ.items() if not k.startswith(("MODKIT_", "D2R_TOOLKIT", "GIT_"))}
        self.env = {**keep, **GIT_ENV, "MODKIT_GAME": str(self.tmp / "no-game"),
                    "MODKIT_CACHE": str(self.tmp / "no-cache"), "MODKIT_CASCLIB": str(self.tmp / "no.dll"),
                    "MODKIT_GHIDRA": str(self.tmp / "no-ghidra"), "MODKIT_GHIDRA_WORK": str(self.tmp / "no-work")}

    def git(self, cwd: Path, *args: str) -> str:
        return subprocess.run(["git", "-C", str(cwd), *args], check=True, capture_output=True, text=True,
                              env=self.env).stdout.strip()

    def make_upstream(self) -> tuple[Path, str]:
        sdk = self.tmp / "sdk"
        (sdk / "include").mkdir(parents=True)
        (sdk / "include" / "x.h").write_text("", encoding="utf-8")
        self.git(self.tmp, "init", "-q", str(sdk))
        self.git(sdk, "add", ".")
        self.git(sdk, "commit", "-q", "-m", "sdk")
        up = self.tmp / "upstream"
        (up / "modkit").mkdir(parents=True)
        (up / "modkit" / "__init__.py").write_text("", encoding="utf-8")
        (up / "tools").mkdir()
        for f in ("tools/toolkit_path.py", "tools/doctor.py", "testing/testing_config.py"):
            (up / f).parent.mkdir(exist_ok=True)
            shutil.copy(ROOT / f, up / f)
        self.git(self.tmp, "init", "-q", str(up))
        self.git(up, "submodule", "add", "-q", str(sdk), "third_party/PluginSDK")
        self.git(up, "add", ".")
        self.git(up, "commit", "-q", "-m", "pinned")
        pin = self.git(up, "rev-parse", "HEAD")
        (up / "later.txt").write_text("", encoding="utf-8")
        self.git(up, "add", ".")
        self.git(up, "commit", "-q", "-m", "later")
        return up, pin

    def doctor(self, tk: Path, mod: Path, *args: str) -> subprocess.CompletedProcess:
        return subprocess.run([sys.executable, str(tk / "tools" / "doctor.py"), "--project", str(mod), *args],
                              capture_output=True, text=True, env=self.env, cwd=self.tmp)

    def test_clean_setup_then_rerun(self):
        up, pin = self.make_upstream()
        repos = self.tmp / "my repos"  # non-default path, with a space
        tk = repos / "d2rAI-toolkit"
        self.git(self.tmp, "clone", "-q", str(up), str(tk))  # a fresh clone sits at the newer commit
        mod = repos / "mod"
        mod.mkdir()
        self.git(mod, "init", "-q")
        (mod / "toolkit.version").write_text(pin + "\n", encoding="utf-8")

        branch = self.git(tk, "symbolic-ref", "HEAD")
        head = self.git(tk, "rev-parse", "HEAD")
        for extra in ((), ("--install",)):  # neither a check nor --install moves the found checkout
            check = self.doctor(tk, mod, "--capability", "plugin", *extra)
            self.assertEqual(check.returncode, 1, check.stdout)
            self.assertIn(f"MISSING: toolkit pin {pin}", check.stdout)
            self.assertNotIn("submodule", check.stdout, "the run stops at a pin problem")
            self.assertEqual((self.git(tk, "symbolic-ref", "HEAD"), self.git(tk, "rev-parse", "HEAD")), (branch, head))
        wt = Path(f"{tk}-{pin[:12]}")
        cmd = f'git -C "{tk}" worktree add --detach "{wt}" {pin}'
        self.assertIn(cmd, check.stdout)
        self.assertIn(f'set "D2R_TOOLKIT={wt}"', check.stdout)
        self.assertIn(f"$env:D2R_TOOLKIT = '{wt}'", check.stdout)
        self.git(tk, "worktree", "add", "-q", "--detach", str(wt), pin)  # what the printed command does
        self.env["D2R_TOOLKIT"] = str(wt)

        first = self.doctor(tk, mod, "--capability", "plugin", "--install")
        self.assertIn(f"OK: toolkit {wt}", first.stdout)
        self.assertIn(f"OK: toolkit pin {pin}", first.stdout)
        self.assertIn("OK: submodule third_party/PluginSDK", first.stdout)
        self.assertTrue((wt / "third_party" / "PluginSDK" / "include" / "x.h").is_file())
        # no game install: game and RE inputs are optional for plugin work, never missing
        self.assertIn("OPTIONAL: D2R install", first.stdout)
        self.assertIn("OPTIONAL: Ghidra", first.stdout)
        self.assertIn("OPTIONAL: submodule third_party/CascLib", first.stdout)
        self.assertFalse([ln for ln in first.stdout.splitlines() if ln.startswith("MISSING:")
                          and not ln.startswith(("MISSING: CMake", "MISSING: MSVC"))], first.stdout)

        rerun = self.doctor(tk, mod, "--capability", "plugin", "--install")
        self.assertEqual(rerun.stdout, first.stdout)
        self.assertNotIn("NOTE:", rerun.stdout)
        self.assertEqual((self.git(tk, "symbolic-ref", "HEAD"), self.git(tk, "rev-parse", "HEAD")), (branch, head))

    def test_moved_submodule_is_left_alone(self):
        up, pin = self.make_upstream()
        tk = self.tmp / "r" / "d2rAI-toolkit"
        self.git(self.tmp, "clone", "-q", "--recurse-submodules", str(up), str(tk))
        sdk = tk / "third_party" / "PluginSDK"
        self.git(sdk, "commit", "-q", "--allow-empty", "-m", "local work")
        moved = self.git(sdk, "rev-parse", "HEAD")
        mod = self.tmp / "r" / "mod"
        mod.mkdir()
        out = self.doctor(tk, mod, "--capability", "plugin", "--install")
        self.assertEqual(out.returncode, 1, out.stdout)
        self.assertIn("MISSING: submodule third_party/PluginSDK - not at the commit the toolkit records", out.stdout)
        self.assertIn(f'git -C "{tk.resolve()}" submodule update --init third_party/PluginSDK', out.stdout)
        self.assertEqual(self.git(sdk, "rev-parse", "HEAD"), moved)

    def test_no_pin_and_docs_only(self):
        tk = self.tmp / "d2rAI-toolkit"
        (tk / "modkit").mkdir(parents=True)
        (tk / "tools").mkdir()
        shutil.copy(ROOT / "tools" / "toolkit_path.py", tk / "tools")
        shutil.copy(ROOT / "tools" / "doctor.py", tk / "tools")
        mod = self.tmp / "mod"
        mod.mkdir()
        out = self.doctor(tk, mod)
        self.assertEqual(out.returncode, 0, out.stdout)
        self.assertIn("OPTIONAL: toolkit.version pin", out.stdout)


if __name__ == "__main__":
    unittest.main()
