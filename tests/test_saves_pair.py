"""modkit.saves.finalize writes the .d2s and its .d2rl sidecar as a recoverable pair (scratch files only)."""
import hashlib
import os
import struct
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from modkit import saves

REAL_REPLACE, REAL_FSYNC, REAL_UNLINK = os.replace, os.fsync, Path.unlink


def fail_on(n, real, *more):
    """A stand-in for `real` that raises on its n-th call (1-based) and on the calls in `more`."""
    calls = []

    def f(*a, **k):
        calls.append(a)
        if len(calls) in (n, *more):
            raise OSError(f"injected failure on call {len(calls)}")
        return real(*a, **k)
    return f


def sidecar_for(d2s: bytes) -> bytes:
    s = bytearray(b"D2RL" + bytes(0x60))
    struct.pack_into("<I", s, 0x38, len(d2s))
    s[0x3C:0x5C] = hashlib.sha256(d2s).digest()
    return bytes(s)


class PairWrite(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp())
        self.d2s = self.dir / "Hero.d2s"
        self.d2rl = self.dir / "Hero.d2rl"
        self.old_d2s = b"\x55\xaa\x55\xaa" + bytes(60)
        self.old_d2rl = sidecar_for(self.old_d2s)
        self.d2s.write_bytes(self.old_d2s)
        self.d2rl.write_bytes(self.old_d2rl)
        self.new = bytearray(b"\x55\xaa\x55\xaa" + bytes(80))

    def tearDown(self):
        for f in self.dir.iterdir():
            f.unlink()
        self.dir.rmdir()

    def names(self):
        return sorted(f.name for f in self.dir.iterdir())

    def assertOldPair(self):
        self.assertEqual(self.d2s.read_bytes(), self.old_d2s)
        self.assertEqual(self.d2rl.read_bytes(), self.old_d2rl)
        self.assertEqual(self.names(), ["Hero.d2rl", "Hero.d2s"])

    def assertNewPair(self):
        d2s, d2rl = self.d2s.read_bytes(), self.d2rl.read_bytes()
        self.assertEqual(len(d2s), 84)
        self.assertEqual(d2rl[0x3C:0x5C], hashlib.sha256(d2s).digest())
        self.assertEqual(d2rl[0x0C:0x2C], hashlib.sha256(d2rl[0x2C:]).digest())

    def test_success_swaps_both_files_in_by_rename(self):
        targets = []

        def replace(src, dst):
            targets.append(Path(dst))
            return REAL_REPLACE(src, dst)
        with mock.patch.object(saves.os, "replace", replace):
            saves.finalize(self.d2s, self.new)
        self.assertIn(self.d2s, targets)  # never rewritten in place, so never torn
        self.assertIn(self.d2rl, targets)
        self.assertNewPair()
        self.assertEqual(self.names(), ["Hero.d2rl", "Hero.d2s"])

    def test_failure_staging_the_sidecar_keeps_old_pair(self):
        # The 2nd fsync is the sidecar's temp: before either live file is touched.
        with mock.patch.object(saves.os, "fsync", fail_on(2, REAL_FSYNC)):
            with self.assertRaises(OSError):
                saves.finalize(self.d2s, self.new)
        self.assertOldPair()

    def test_failure_during_backup_keeps_old_pair(self):
        # The 4th fsync is the sidecar's backup copy.
        with mock.patch.object(saves.os, "fsync", fail_on(4, REAL_FSYNC)):
            with self.assertRaises(OSError):
                saves.finalize(self.d2s, self.new)
        self.assertOldPair()

    def test_failure_between_the_pair_restores_old_pair(self):
        # os.replace calls: 1-2 publish the backups, 3 swaps the .d2s, 4 the sidecar.
        with mock.patch.object(saves.os, "replace", fail_on(4, REAL_REPLACE)):
            with self.assertRaisesRegex(OSError, "injected failure on call 4"):
                saves.finalize(self.d2s, self.new)
        self.assertOldPair()

    def test_failed_restore_leaves_a_recoverable_backup_pair(self):
        # The sidecar swap (4) and the .d2s restore (5) fail: the old pair must survive as backups.
        with mock.patch.object(saves.os, "replace", fail_on(4, REAL_REPLACE, 5)):
            with self.assertRaisesRegex(OSError, "recover"):
                saves.finalize(self.d2s, self.new)
        self.assertNotEqual(self.d2s.read_bytes(), self.old_d2s)  # the half-written state this guards against
        with self.assertRaisesRegex(OSError, "did not finish"):  # no write on top of the only good copy
            saves.finalize(self.d2s, self.new)
        self.assertEqual(saves.recover(self.d2s), [self.d2s, self.d2rl])
        self.assertOldPair()
        saves.finalize(self.d2s, self.new)  # unblocked once recovered
        self.assertNewPair()

    def test_torn_backup_never_replaces_a_good_pair(self):
        (self.dir / "Hero.d2s.modkit-bak").write_bytes(b"\x55\xaa" + bytes(8))  # killed mid-copy
        self.assertEqual(saves.recover(self.d2s), [])
        self.assertOldPair()
        (self.dir / "Hero.d2s.modkit-bak").write_bytes(b"\x55\xaa" + bytes(8))
        saves.finalize(self.d2s, self.new)  # a matching live pair is not blocked by a stale backup
        self.assertNewPair()
        self.assertEqual(self.names(), ["Hero.d2rl", "Hero.d2s"])

    def test_cleanup_failure_after_swap_keeps_the_new_pair(self):
        def unlink(p, missing_ok=False):
            if p.name.endswith(".modkit-bak"):
                raise PermissionError("held by a scanner")
            return REAL_UNLINK(p, missing_ok=missing_ok)
        with mock.patch.object(saves.Path, "unlink", unlink):
            saves.finalize(self.d2s, self.new)  # the edit is done: no error
        self.assertNewPair()
        self.assertEqual(saves.recover(self.d2s), [])  # a finished edit is never undone
        self.assertNewPair()
        self.assertEqual(self.names(), ["Hero.d2rl", "Hero.d2s"])
        saves.finalize(self.d2s, self.new)  # and the next write is not blocked
        self.assertNewPair()

    def test_no_sidecar(self):
        self.d2rl.unlink()
        with mock.patch.object(saves.os, "replace", fail_on(2, REAL_REPLACE)):
            with self.assertRaises(OSError):
                saves.finalize(self.d2s, self.new)
        self.assertEqual(self.d2s.read_bytes(), self.old_d2s)
        saves.finalize(self.d2s, self.new)
        self.assertEqual(self.names(), ["Hero.d2s"])


if __name__ == "__main__":
    unittest.main()
