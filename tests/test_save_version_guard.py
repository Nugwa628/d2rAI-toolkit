"""Save tools refuse a .d2s version word they do not list (#382): 1.4.0 writes 0x44520006."""
import struct
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "testing"))
from modkit import saves  # noqa: E402
import save_edit  # noqa: E402


def d2s(word: int) -> bytes:
    return b"\x55\xaa\x55\xaa" + struct.pack("<I", word) + bytes(0x200)


class VersionGuard(unittest.TestCase):
    def test_listed_words_pass_and_others_are_refused(self):
        for ok in (0x69, 0x44520005):
            saves.check_version(d2s(ok))
        with self.assertRaisesRegex(ValueError, "0x44520006"):
            saves.check_version(d2s(0x44520006))

    def test_save_edit_refuses_version_6_and_writes_nothing(self):
        p = Path(tempfile.mkdtemp()) / "Hero.d2s"
        p.write_bytes(d2s(0x44520006))
        with self.assertRaises(save_edit.SaveEditError):
            save_edit.unlock_difficulties(p)
        self.assertEqual(p.read_bytes(), d2s(0x44520006))
        self.assertEqual(len(save_edit.unlocked(d2s(0x69))), 0x208)

    def test_save_class_refuses_version_6(self):
        p = Path(tempfile.mkdtemp()) / "Hero.d2s"
        p.write_bytes(d2s(0x44520006))
        with self.assertRaisesRegex(ValueError, "version word"):
            saves.Save(p, {})


if __name__ == "__main__":
    unittest.main()
