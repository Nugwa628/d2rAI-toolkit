"""Tests for testing/install_target.py: slots and backups come from the testing config, not a path pattern.

Synthetic temp dirs only; no game.
"""
import contextlib
import datetime
import io
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "testing"))
import install_target as it  # noqa: E402

DAY = datetime.date(2026, 11, 30)


class Slots(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.source = self.game(self.tmp / "source")
        self.slot2 = self.game(self.tmp / "anywhere" / "two")
        self.config = self.tmp / "cfg" / "testing.toml"
        self.write_config()

    def game(self, d):
        d.mkdir(parents=True)
        (d / "D2R.exe").write_bytes(b"")
        return d

    def write_config(self, extra=""):
        self.config.parent.mkdir(exist_ok=True)
        self.config.write_text(
            f'[game]\ninstall_dir = "{self.source.as_posix()}"\nslots_dir = "{(self.tmp / "slots").as_posix()}"\n'
            f'slot_dirs = {{ "2" = "{self.slot2.as_posix()}" }}\nslot_count = 3\n'
            f'[mod]\nfolder = "MyMod"\n[saves]\nroot = "{(self.tmp / "saves").as_posix()}"\n{extra}'
            f'[runs]\ndir = "{(self.tmp / "runs").as_posix()}"\n', encoding="utf-8")

    def lock(self, n, owner):
        d = self.tmp / "runs" / f"game.lock.{n}"
        d.mkdir(parents=True)
        (d / "owner.txt").write_text(owner, encoding="utf-8")

    def env(self, run=None):
        return {"MODKIT_TESTING_CONFIG": str(self.config), **({"MODKIT_RUN": run} if run else {})}

    def resolve(self, game, run=None, **kw):
        return it.resolve(str(game), env=self.env(run), cwd=str(self.tmp), today=DAY, **kw)


class Gate(Slots):
    def test_arbitrary_path_slot_needs_its_lock(self):
        with self.assertRaisesRegex(it.Refused, "not locked"):
            self.resolve(self.slot2, run="lane")
        self.lock(2, "other")
        with self.assertRaisesRegex(it.Refused, "not locked"):
            self.resolve(self.slot2, run="lane")
        shutil.rmtree(self.tmp / "runs")
        self.lock(2, "lane")
        slot, backup = self.resolve(self.slot2, run="lane")
        self.assertEqual(slot, 2)
        # <config folder>/backups/stray-plugins-<date>/<slot folder name>
        self.assertEqual(Path(backup), self.config.parent / "backups" / "stray-plugins-2026-11-30" / "two")

    def test_manual_development_install(self):
        dev = self.game(self.tmp / "dev")
        self.assertEqual(self.resolve(dev)[0], None)
        slot, backup = it.resolve(str(dev), env={}, cwd=str(self.tmp), today=DAY)  # no config at all
        self.assertEqual(slot, None)
        self.assertEqual(Path(backup).parent.parent, Path.home() / ".d2r-modkit" / "backups")

    def test_source_game_is_refused(self):
        for game in (self.source, self.source / "mods"):
            with self.assertRaisesRegex(it.Refused, "source game"):
                self.resolve(game, run="lane")

    def test_slot_of_another_config_is_refused(self):
        other = self.game(self.tmp / "Slot7")
        (other / "D2RLoader-s7.exe").write_bytes(b"")
        with self.assertRaisesRegex(it.Refused, "no testing config names it"):
            self.resolve(other, run="lane")

    def test_config_without_install_dir_is_refused(self):
        self.config.write_text('[game]\nslots_dir = "x"\n', encoding="utf-8")
        with self.assertRaisesRegex(it.Refused, "install_dir"):
            self.resolve(self.tmp, run="lane")

    def test_shared_save_folder_config_is_refused(self):  # one slot's run must not touch another's saves
        self.write_config('slot_name = "same"\nslot1_name = "same"\n')
        with self.assertRaisesRegex(it.Refused, "does not load"):
            self.resolve(self.slot2, run="lane")

    def test_backup_inside_the_game_is_refused(self):
        self.lock(2, "lane")
        with self.assertRaisesRegex(it.Refused, "inside"):
            self.resolve(self.slot2, run="lane", backup_dir=str(self.slot2 / "bak"))
        slot, backup = self.resolve(self.slot2, run="lane", backup_dir=str(self.tmp / "bak"))
        self.assertTrue(backup.startswith(str(self.tmp / "bak")))

    @unittest.skipUnless(os.name == "nt", "junctions are Windows")
    def test_slot_through_a_junction(self):
        link = self.tmp / "link-two"
        subprocess.run(["cmd", "/c", "mklink", "/J", str(link), str(self.slot2)], check=True, capture_output=True)
        self.addCleanup(os.rmdir, link)  # the junction only, never its target
        self.lock(2, "lane")
        self.assertEqual(self.resolve(link, run="lane")[0], 2)
        src_link = self.tmp / "link-source"
        subprocess.run(["cmd", "/c", "mklink", "/J", str(src_link), str(self.source)], check=True, capture_output=True)
        self.addCleanup(os.rmdir, src_link)
        with self.assertRaisesRegex(it.Refused, "source game"):
            self.resolve(src_link, run="lane")


class Cli(Slots):
    def main(self, game, run=None):
        out = io.StringIO()
        with mock.patch.dict("os.environ", self.env(run)), contextlib.redirect_stdout(out):
            rc = it.main(["--game", str(game)])
        return rc, out.getvalue()

    def test_a_locked_slot_prints_slot_config_and_backup(self):
        self.lock(2, "lane")
        rc, out = self.main(self.slot2, run="lane")
        self.assertEqual(rc, 0, out)
        lines = out.splitlines()
        self.assertEqual(lines[0], "slot=2")
        self.assertEqual(Path(lines[1].split("=", 1)[1]), self.config)
        self.assertTrue(lines[2].startswith("backup="))

    def test_refused_exits_2(self):
        rc, out = self.main(self.source, run="lane")
        self.assertEqual(rc, 2)
        self.assertTrue(out.startswith("refused: "), out)


if __name__ == "__main__":
    unittest.main()
