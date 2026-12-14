"""clone_character copies a save under a new name and keeps the pair valid (#481)."""
import struct
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "testing"))
import save_edit  # noqa: E402

MAGIC = b"\x55\xaa\x55\xaa" + struct.pack("<I", 0x69)


class CloneCharacter(unittest.TestCase):
    def test_renames_and_fixes_checksum(self):
        with tempfile.TemporaryDirectory() as d:
            src = Path(d) / "testbar.d2s"
            src.write_bytes(MAGIC + bytes(0x200))
            out = save_edit.clone_character(src, "testgh")
            data = out.read_bytes()
            self.assertEqual(data[0x12B:0x131], b"testgh")
            self.assertEqual(struct.unpack_from("<I", data, 8)[0], len(data))
            with self.assertRaises(save_edit.SaveEditError):
                save_edit.clone_character(src, "testgh")

    def test_bare_removes_items_and_corpse(self):
        with tempfile.TemporaryDirectory() as d:
            src = Path(d) / "cartos.d2s"
            head = MAGIC + bytes(0x2F5) + b"gf\xff\xffif" + bytes(30)
            src.write_bytes(head + b"JM\x01\0ITEM" + b"JM\x01\0" + bytes(12) + b"JM\0\0" + b"jfkf\0\x01")
            data = save_edit.clone_character(src, "testgh", bare=True).read_bytes()
            self.assertEqual(data[len(head):], b"JM\0\0JM\0\0jfkf\0\x01")

    def test_refuses_existing_sidecar_and_non_ascii_name(self):
        with tempfile.TemporaryDirectory() as d:
            src = Path(d) / "testbar.d2s"
            src.write_bytes(MAGIC + bytes(0x200))
            (Path(d) / "testgh.d2rl").write_bytes(b"x")
            with self.assertRaises(save_edit.SaveEditError):
                save_edit.clone_character(src, "testgh")
            with self.assertRaises(save_edit.SaveEditError):
                save_edit.clone_character(src, "testghé")


if __name__ == "__main__":
    unittest.main()
