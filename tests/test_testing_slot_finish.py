"""Offline fixtures for retaining a verified source build."""
from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "testing"))

import force_ds1
import game_slots as gs
import release_install as ri
import slot_finish as sf
import testing_config as tc


class SlotFinishTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.cfg = tc.Config({"game": {"install_dir": "game", "slots_dir": "slots"},
                              "runs": {"dir": "runs"}}, base_dir=tmp.name)
        for slot in (2, 3):
            gs.acquire(self.cfg, slot, "lane", pid=0)
            for file in map(Path, self.cfg.modinfo_paths(slot)):
                file.parent.mkdir(parents=True, exist_ok=True)
                file.write_text(json.dumps({"savepath": self.cfg.save_name(slot) + "/"}), encoding="utf-8")
        patch = mock.patch.object(gs, "slot_processes", return_value=[])
        self.processes = patch.start()
        self.addCleanup(patch.stop)

    def finish(self, slot=2, kind="merged", owner="lane"):
        return sf.finish(self.cfg, slot, "a" * 40, kind, "installed data hashes match", owner)

    def test_retains_both_builds_and_their_same_parent_backups(self):
        for slot, kind in ((2, "candidate"), (3, "merged")):
            with self.subTest(slot=slot):
                mod = Path(self.cfg.mod_dir(slot))
                old = mod.with_name(mod.name + ".pre-test")
                old.mkdir()
                (old / "old.txt").write_bytes(b"old")
                (mod / "build.txt").write_bytes(b"verified")
                receipt = self.finish(slot, kind)
                self.assertEqual(json.loads(receipt.read_text(encoding="utf-8")),
                                 {"slot": slot, "mod": self.cfg.mod_folder(), "owner": "lane",
                                  "sha": "a" * 40, "kind": kind, "evidence": "installed data hashes match"})
                self.assertEqual((mod / "build.txt").read_bytes(), b"verified")
                self.assertEqual((old / "old.txt").read_bytes(), b"old")
                self.assertIsNone(gs.lock_info(self.cfg, slot))

    def test_refuses_slot_one_wrong_owner_and_running_slot(self):
        with self.assertRaisesRegex(ri.ReleaseError, "slot 1"):
            self.finish(1)
        with self.assertRaisesRegex(ri.ReleaseError, "not locked"):
            self.finish(owner="another-lane")
        self.processes.return_value = [(11, "game")]
        with self.assertRaisesRegex(ri.ReleaseError, "running game"):
            self.finish()
        self.assertEqual(gs.lock_info(self.cfg, 2).owner, "lane")

    def test_requires_recovery_or_cleanup_before_closeout(self):
        state = Path(ri.state_file(self.cfg, 2))
        state.parent.mkdir()
        state.write_text("{}", encoding="utf-8")
        with self.assertRaisesRegex(gs.SlotError, "restore"):
            self.finish()
        state.unlink()
        lvlprest = Path(self.cfg.slot_dir(2)) / force_ds1.rel_path(self.cfg.mod_folder())
        lvlprest.parent.mkdir(parents=True)
        original = lvlprest.with_name(lvlprest.name + force_ds1.BACKUP_SUFFIX)
        original.write_bytes(b"original")
        lvlprest.write_bytes(b"temporary")
        with self.assertRaisesRegex(gs.SlotError, "DS1 override"):
            self.finish()
        self.assertEqual(gs.lock_info(self.cfg, 2).owner, "lane")
        force_ds1.reset(force_ds1.lvlprest_path(self.cfg, 2, owner="lane"))
        self.finish()
        self.assertEqual(lvlprest.read_bytes(), b"original")
        self.assertIsNone(gs.lock_info(self.cfg, 2))

    def test_savepath_and_receipt_failures_keep_the_lock(self):
        info = Path(self.cfg.modinfo_paths(2)[0])
        original = info.read_bytes()
        info.write_text('{"savepath": "MyMod/"}', encoding="utf-8")
        with self.assertRaisesRegex(gs.SlotError, "savepath"):
            self.finish()
        info.write_bytes(original)
        with mock.patch.object(Path, "replace", side_effect=PermissionError("locked")):
            with self.assertRaises(PermissionError):
                self.finish()
        self.assertEqual(gs.lock_info(self.cfg, 2).owner, "lane")
        self.assertEqual(list(Path(self.cfg.run_dir("lane")).iterdir()), [])
        self.finish()
