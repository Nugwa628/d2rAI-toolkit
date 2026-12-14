"""release/companions.py on synthetic zips: no network, no game. Run: python -m unittest discover tests"""
import hashlib
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "release"))
import companions  # noqa: E402

ITEM_RANGES = "[d2rcore.items]\nitem_stat_ranges = true\n"
TABLES = ["armor", "weapons", "misc", "itemtypes", "skills", "itemstatcost"]


def link_dir(link: Path, target: Path) -> None:
    """A junction on Windows (what a game-data style link is), a directory symlink elsewhere."""
    if os.name == "nt":
        subprocess.run(["cmd", "/c", "mklink", "/J", str(link), str(target)], check=True, capture_output=True)
    else:
        os.symlink(target, link, target_is_directory=True)


def make_zip(files: dict) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        for name, data in files.items():
            z.writestr(name, data)
    return buf.getvalue()


class CompanionTests(unittest.TestCase):
    def project(self, tmp: Path, zipped: bytes, sha=None, **entry) -> Path:
        (tmp / "companions").mkdir()
        (tmp / "companions" / "filter.json").write_text('{"version": 3, "rules": []}')
        manifest = {"config": ["companions/config/", "companions/filter.json"],
                    "companions": [{"name": "X", "repo": "o/r", "tag": "t", "asset": "x.zip",
                                    "sha256": sha or hashlib.sha256(zipped).hexdigest(),
                                    "files": {"d2rloader/plugins/x.dll": "d2rloader/plugins/x.dll",
                                              "Other.mpq/data/sfx/": "Mod.mpq/data/sfx/"}, **entry}]}
        self.write_manifest(tmp, manifest)
        return tmp

    @staticmethod
    def write_manifest(root: Path, manifest: dict):
        (root / "companions" / "manifest.json").write_text(json.dumps(manifest))

    def test_unpacks_only_listed_files(self):
        zipped = make_zip({"d2rloader/plugins/x.dll": b"dll", "Other.mpq/data/sfx/a.flac": b"a",
                           "Other.mpq/data/global/excel/sounds.txt": b"not ours"})
        with tempfile.TemporaryDirectory() as tmp:
            root = self.project(Path(tmp), zipped)
            written = companions.fetch(root, download=lambda *a: zipped)
            out = root / "generated" / "companions"
            self.assertEqual(sorted(written), ["Mod.mpq/data/sfx/a.flac", "d2rloader/config/filter.json",
                                               "d2rloader/plugins/x.dll"])
            self.assertEqual((out / "d2rloader/plugins/x.dll").read_bytes(), b"dll")
            self.assertFalse((out / "Other.mpq").exists())

    def test_commit_entry_takes_the_raw_file(self):
        dll = b"raw dll"
        with tempfile.TemporaryDirectory() as tmp:
            root = self.project(Path(tmp), b"")
            self.write_manifest(root, {"companions": [{"name": "Y", "repo": "o/r", "commit": "abc", "asset": "release/y.dll",
                                                       "sha256": hashlib.sha256(dll).hexdigest(),
                                                       "files": {"release/y.dll": "d2rloader/plugins/y.dll"}}]})
            calls = []
            written = companions.fetch(root, download=lambda *a: calls.append(a) or dll)
            self.assertEqual(calls, [("o/r", "abc", "release/y.dll", True)])
            self.assertEqual(written, ["d2rloader/plugins/y.dll"])  # no "config" key: the default folder is empty/missing
            self.assertEqual((root / "generated/companions/d2rloader/plugins/y.dll").read_bytes(), dll)

    def test_our_configs_replace_the_zip_defaults(self):
        zipped = make_zip({"d2rloader/plugins/x.dll": b"dll", "Other.mpq/data/sfx/a": b"", "config/x.toml": b"theirs"})
        with tempfile.TemporaryDirectory() as tmp:
            root = self.project(Path(tmp), zipped)
            manifest = json.loads((root / "companions" / "manifest.json").read_text())
            manifest["companions"][0]["files"]["config/x.toml"] = "d2rloader/config/x.toml"
            self.write_manifest(root, manifest)
            (root / "companions" / "config").mkdir()
            (root / "companions" / "config" / "x.toml").write_text("ours")
            written = companions.fetch(root, download=lambda *a: zipped)
            self.assertEqual((root / "generated/companions/d2rloader/config/x.toml").read_text(), "ours")
            self.assertEqual(written.count("d2rloader/config/x.toml"), 1)

    def test_config_folder_keeps_subfolders(self):
        zipped = make_zip({"d2rloader/plugins/x.dll": b"dll", "Other.mpq/data/sfx/a": b""})
        with tempfile.TemporaryDirectory() as tmp:
            root = self.project(Path(tmp), zipped)
            (root / "companions" / "config" / "filter").mkdir(parents=True)
            (root / "companions" / "config" / "filter" / "a.json").write_text("{}")
            written = companions.fetch(root, download=lambda *a: zipped)
            self.assertIn("d2rloader/config/filter/a.json", written)
            self.assertTrue((root / "generated/companions/d2rloader/config/filter/a.json").is_file())

    def test_bare_release_asset_is_one_file(self):
        mpq = b"bare mpq"
        with tempfile.TemporaryDirectory() as tmp:
            root = self.project(Path(tmp), b"")
            self.write_manifest(root, {"companions": [{"name": "Z", "repo": "o/r", "tag": "1.0", "asset": "z.mpq",
                                                       "sha256": hashlib.sha256(mpq).hexdigest(),
                                                       "files": {"z.mpq": "d2rloader/plugins/z.mpq"}}]})
            written = companions.fetch(root, download=lambda *a: mpq)
            self.assertEqual(written, ["d2rloader/plugins/z.mpq"])
            self.assertEqual((root / "generated/companions/d2rloader/plugins/z.mpq").read_bytes(), mpq)

    def test_url_entry_downloads_that_url(self):
        zipped = make_zip({"d2rloader/plugins/x.dll": b"hub dll"})
        with tempfile.TemporaryDirectory() as tmp:
            root = self.project(Path(tmp), b"")
            self.write_manifest(root, {"companions": [{"name": "H", "url": "https://hub.example.com/releases/1/download",
                                                       "asset": "h.zip", "sha256": hashlib.sha256(zipped).hexdigest(),
                                                       "files": {"d2rloader/plugins/x.dll": "d2rloader/plugins/h.dll"}}]})
            calls = []
            written = companions.fetch(root, download=lambda *a, **k: calls.append((a, k)) or zipped)
            self.assertEqual(calls, [((None, None, "h.zip"), {"url": "https://hub.example.com/releases/1/download"})])
            self.assertIn("d2rloader/plugins/h.dll", written)
            self.assertEqual((root / "generated/companions/d2rloader/plugins/h.dll").read_bytes(), b"hub dll")

    def test_refuses_a_hash_mismatch_or_missing_file(self):
        for zipped, sha, msg in [(make_zip({"d2rloader/plugins/x.dll": b"1", "Other.mpq/data/sfx/a": b""}), "0" * 64,
                                  "SHA-256"),
                                 (make_zip({"d2rloader/plugins/x.dll": b"1"}), None, "no Other.mpq/data/sfx/")]:
            with self.subTest(msg), tempfile.TemporaryDirectory() as tmp:
                root = self.project(Path(tmp), zipped, sha)
                with self.assertRaisesRegex(companions.CompanionError, msg):
                    companions.fetch(root, download=lambda *a: zipped)
                self.assertFalse((root / "generated" / "companions").exists())

    def test_manifest_problems_are_refused(self):
        bad = [({"files": {"a": "../escape.dll"}}, "relative path"), ({"files": {"a": "/abs.dll"}}, "relative path"),
               ({"files": {}}, "files"), ({"sha256": "abc"}, "sha256")]
        for change, msg in bad:
            with self.subTest(msg), tempfile.TemporaryDirectory() as tmp:
                root = self.project(Path(tmp), b"zip")
                manifest = json.loads((root / "companions" / "manifest.json").read_text())
                manifest["companions"][0].update(change)
                self.write_manifest(root, manifest)
                with self.assertRaisesRegex(companions.CompanionError, msg):
                    companions.load_manifest(root)

    def test_zip_entry_cannot_leave_the_mod_folder(self):
        zipped = make_zip({"pack/../../evil.dll": b"x"})
        with tempfile.TemporaryDirectory() as tmp:
            root = self.project(Path(tmp), zipped, files={"pack/": "d2rloader/plugins/"})
            with self.assertRaisesRegex(companions.CompanionError, "leave the mod folder"):
                companions.fetch(root, download=lambda *a: zipped)

    def test_backslash_destinations_cannot_escape(self):
        for dst in ["..\\escape.dll", "\\abs.dll", "a\\..\\..\\x", "C:\\abs.dll", "C:abs.dll"]:
            with self.subTest(dst), tempfile.TemporaryDirectory() as tmp:
                root = self.project(Path(tmp), b"zip")
                manifest = json.loads((root / "companions" / "manifest.json").read_text())
                manifest["companions"][0]["files"] = {"a": dst}
                self.write_manifest(root, manifest)
                with self.assertRaisesRegex(companions.CompanionError, "relative path"):
                    companions.load_manifest(root)

    def test_zip_entry_with_backslashes_cannot_leave_the_mod_folder(self):
        zipped = make_zip({"pack/..\\..\\evil.dll": b"x"})
        with tempfile.TemporaryDirectory() as tmp:
            root = self.project(Path(tmp), zipped, files={"pack/": "d2rloader/plugins/"})
            with self.assertRaisesRegex(companions.CompanionError, "leave the mod folder"):
                companions.fetch(root, download=lambda *a: zipped)
            self.assertFalse((root / "generated" / "evil.dll").exists())
            self.assertFalse((root / "generated" / "companions").exists())

    def test_bad_filter_table_names_and_sources_are_refused(self):
        bad = [({"filter_tables": ["..\\x"]}, "filter_tables"), ({"filter_tables": ["a/b"]}, "filter_tables"),
               ({"tag": None}, "tag"), ({"repo": None}, "repo"), ({"commit": "abc"}, "exactly one"),
               ({"game": "3.3.1"}, "major.minor")]
        for change, msg in bad:
            with self.subTest(msg), tempfile.TemporaryDirectory() as tmp:
                root = self.project(Path(tmp), b"zip")
                manifest = json.loads((root / "companions" / "manifest.json").read_text())
                for k, v in change.items():
                    if v is None:
                        manifest["companions"][0].pop(k)
                    else:
                        manifest["companions"][0][k] = v
                self.write_manifest(root, manifest)
                with self.assertRaisesRegex(companions.CompanionError, msg):
                    companions.load_manifest(root)
        with tempfile.TemporaryDirectory() as tmp:
            root = self.project(Path(tmp), b"zip")
            manifest = json.loads((root / "companions" / "manifest.json").read_text())
            manifest["companions"] = ["nope"]
            self.write_manifest(root, manifest)
            with self.assertRaisesRegex(companions.CompanionError, "object"):
                companions.load_manifest(root)

    def project_manifest_sha(self, root: Path, blob: bytes):
        manifest = json.loads((root / "companions" / "manifest.json").read_text())
        manifest["companions"][0]["sha256"] = hashlib.sha256(blob).hexdigest()
        self.write_manifest(root, manifest)

    def test_corrupt_zip_keeps_the_old_tree_and_leaves_no_temp(self):
        good = make_zip({"d2rloader/plugins/x.dll": b"dll", "Other.mpq/data/sfx/a.flac": b"a"})
        with tempfile.TemporaryDirectory() as tmp:
            root = self.project(Path(tmp), good)
            companions.fetch(root, download=lambda *a: good)
            bad = b"not a zip"
            self.project_manifest_sha(root, bad)
            with self.assertRaisesRegex(companions.CompanionError, "BadZipFile"):
                companions.fetch(root, download=lambda *a: bad)
            self.assertTrue((root / "generated" / "companions" / "d2rloader" / "plugins" / "x.dll").is_file())
            self.assertFalse((root / "generated" / "companions.tmp").exists())

    def test_d2rloader_toml_cannot_be_a_config_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = self.project(Path(tmp), b"zip")
            manifest = json.loads((root / "companions" / "manifest.json").read_text())
            manifest["config"] = ["companions/d2rloader.toml"]
            self.write_manifest(root, manifest)
            with self.assertRaisesRegex(companions.CompanionError, "d2rloader.toml"):
                companions.load_manifest(root)
            manifest["config"] = ["companions/config/"]
            self.write_manifest(root, manifest)
            (root / "companions" / "config").mkdir()
            (root / "companions" / "config" / "D2RLoader.toml").write_text("x")
            blob = make_zip({"d2rloader/plugins/x.dll": b"dll", "Other.mpq/data/sfx/a.flac": b"a"})
            self.project_manifest_sha(root, blob)
            with self.assertRaisesRegex(companions.CompanionError, "d2rloader.toml"):
                companions.fetch(root, download=lambda *a: blob)

    def test_files_cannot_map_to_d2rloader_toml(self):  # #654
        with tempfile.TemporaryDirectory() as tmp:
            root = self.project(Path(tmp), b"zip")
            manifest = json.loads((root / "companions" / "manifest.json").read_text())
            for dst in ("d2rloader/config/d2rloader.toml", "D2RLoader/Config/D2RLoader.TOML",
                        "d2rloader\\config\\d2rloader.toml", "./d2rloader//config/d2rloader.toml",
                        "D2RLOADER\\config/D2RLoader.toml", "d2rloader/config/d2rloader.toml.",
                        "d2rloader /config. /d2rloader.toml . ", "d2rloader/config/D2RLOA~1.TOM",
                        "D2RLOA~1/CONFIG/d2rloader.toml"):   # 8.3 aliases open the same file on Windows
                manifest["companions"][0]["files"] = {"x.toml": dst}
                self.write_manifest(root, manifest)
                with self.assertRaisesRegex(companions.CompanionError, "d2rloader.toml", msg=dst):
                    companions.load_manifest(root)
            for ok in ("d2rloader/config/x.toml", "d2rloader/config/sub/d2rloader.toml"):   # a plugin's own config
                manifest["companions"][0]["files"] = {"x.toml": ok}
                self.write_manifest(root, manifest)
                companions.load_manifest(root)
            manifest["companions"][0]["files"] = {"cfg/": "d2rloader/config/"}   # a folder mapping reaches it at fetch
            self.write_manifest(root, manifest)
            blob = make_zip({"cfg/D2RLoader.toml": b"theirs"})
            self.project_manifest_sha(root, blob)
            with self.assertRaisesRegex(companions.CompanionError, "d2rloader.toml"):
                companions.fetch(root, download=lambda *a: blob)
            manifest["companions"][0]["files"] = {"cfg/": "d2rloader/plugins/"}
            self.write_manifest(root, manifest)
            self.project_manifest_sha(root, blob)
            (root / "companions" / "config").mkdir()
            (root / "companions" / "config" / "D2RLOA~1.TOM").write_text("x")   # an 8.3 alias as a config file
            with self.assertRaisesRegex(companions.CompanionError, "d2rloader.toml"):
                companions.fetch(root, download=lambda *a: blob)

    def test_game_version_check(self):
        info = "Branch!STRING:0|Active!DEC:1|Version!STRING:0\nus|0|2.9.11111.0\nus|1|3.3.93847.0\n"
        manifest = {"game": "3.3", "companions": [{"name": "A"}, {"name": "B", "game": "3.4"}]}
        warned = []
        with tempfile.TemporaryDirectory() as tmp:
            game = Path(tmp)
            (game / ".build.info").write_text(info)
            self.assertEqual(companions.game_version(game), "3.3")
            companions.check_game(game, {"game": "3.3", "companions": [{"name": "A"}]}, warned.append)
            with self.assertRaisesRegex(companions.CompanionError, r"game is 3\.3.*B \(built for 3\.4\)"):
                companions.check_game(game, manifest, warned.append)
            companions.check_game(game, {"companions": [{"name": "A"}]}, warned.append)  # no game field: no check
            self.assertEqual(warned, [])
            (game / ".build.info").write_text(info.replace("3.3.93847.0", "3.4.12345.0"))
            with self.assertRaisesRegex(companions.CompanionError, "game is 3.4"):
                companions.check_game(game, {"game": "3.3", "companions": [{"name": "A"}]}, warned.append)

    def test_unreadable_game_version_warns_and_goes_on(self):
        warned = []
        with tempfile.TemporaryDirectory() as tmp:
            companions.check_game(Path(tmp), {"game": "3.3", "companions": [{"name": "A"}]}, warned.append)
        self.assertEqual(len(warned), 1)
        self.assertIn("A", warned[0])

    def test_overlay_applies_loader_settings_once_and_keeps_others(self):
        zipped = make_zip({"d2rloader/plugins/x.dll": b"dll", "Other.mpq/data/sfx/a.flac": b"a"})
        with tempfile.TemporaryDirectory() as tmp:
            root = self.project(Path(tmp), zipped, loader_settings={"d2rcore.items": {"item_stat_ranges": True}})
            companions.fetch(root, download=lambda *a: zipped)
            mod = root / "game" / "mods" / "Mod"
            toml = mod / "d2rloader" / "config" / "d2rloader.toml"
            toml.parent.mkdir(parents=True)
            toml.write_text('[d2rcore.save_format]\nmode = "extended"')
            companions.overlay(root, mod)
            companions.overlay(root, mod)
            self.assertEqual(toml.read_text(), '[d2rcore.save_format]\nmode = "extended"\n' + ITEM_RANGES)
            self.assertTrue((mod / "d2rloader" / "config" / "filter.json").is_file())
            # the loader's own template: section present, key commented out
            toml.write_text("[d2rcore.items]\n# item_stat_ranges = false\n\n[d2rcore.stash]\n")
            companions.overlay(root, mod)
            self.assertEqual(toml.read_text(), ITEM_RANGES + "# item_stat_ranges = false\n\n[d2rcore.stash]\n")
            # a player's own value stays, and a key of another section does not count
            toml.write_text("[d2rcore.items]\nitem_stat_ranges = false\n")
            companions.overlay(root, mod)
            self.assertEqual(toml.read_text(), "[d2rcore.items]\nitem_stat_ranges = false\n")
            toml.write_text("[d2rcore.other]\nitem_stat_ranges = false\n")
            companions.overlay(root, mod)
            self.assertEqual(toml.read_text(), "[d2rcore.other]\nitem_stat_ranges = false\n" + ITEM_RANGES)

    def test_apply_settings_writes_a_list_as_a_toml_array(self):
        with tempfile.TemporaryDirectory() as tmp:
            toml = Path(tmp) / "d2rloader.toml"
            order = {"d2rloader.plugins": {"load_order": ["a", "*", "b"]}}
            toml.write_text('[d2rloader.plugins]\n# load_order = ["x", "*"]\n')  # the loader's template
            companions.apply_settings(toml, order)
            self.assertEqual(toml.read_text(), '[d2rloader.plugins]\nload_order = ["a", "*", "b"]\n# load_order = ["x", "*"]\n')
            toml.write_text('[d2rloader.plugins]\nload_order = ["mine"]\n')  # a player's own order stays
            companions.apply_settings(toml, order)
            self.assertEqual(toml.read_text(), '[d2rloader.plugins]\nload_order = ["mine"]\n')

    def test_install_removes_only_dropped_companion_files(self):
        zipped = make_zip({"d2rloader/plugins/x.dll": b"dll", "Other.mpq/data/sfx/a.flac": b"a"})
        with tempfile.TemporaryDirectory() as tmp:
            root = self.project(Path(tmp), zipped)
            companions.fetch(root, download=lambda *a: zipped)
            mod = root / "game" / "mods" / "Mod"
            plugins = mod / "d2rloader" / "plugins"
            companions.overlay(root, mod, prune=True)
            (plugins / "foreign.dll").write_bytes(b"other")  # not ours: never touched
            # the manifest drops the companion; a second one stays
            gone_zip = make_zip({"d2rloader/plugins/y.dll": b"y"})
            manifest = json.loads((root / "companions" / "manifest.json").read_text())
            manifest["companions"] = [dict(manifest["companions"][0], asset="y.zip", sha256=hashlib.sha256(gone_zip).hexdigest(),
                                           files={"d2rloader/plugins/y.dll": "d2rloader/plugins/y.dll"})]
            self.write_manifest(root, manifest)
            companions.fetch(root, download=lambda *a: gone_zip)
            self.assertEqual(companions.overlay(root, mod, prune=True),
                             ["Mod.mpq/data/sfx/a.flac", "d2rloader/plugins/x.dll"])
            self.assertEqual(sorted(p.name for p in plugins.iterdir()), ["foreign.dll", "y.dll"])
            self.assertEqual(companions.overlay(root, mod, prune=True), [])
            # without a record (an older install) or without prune (the stager) nothing is deleted
            (plugins / "x.dll").write_bytes(b"old")
            (mod / companions.RECORD).unlink()
            self.assertEqual(companions.overlay(root, mod, prune=True), [])
            self.assertTrue((plugins / "x.dll").is_file())

    def test_failed_record_write_leaves_existing_record_intact(self):
        with tempfile.TemporaryDirectory() as tmp:
            mod = Path(tmp)
            record = mod / companions.RECORD
            companions.prune_dropped(mod, {"old.dll"})
            original = record.read_bytes()

            def partial_write(paths, stream, **kwargs):
                stream.write('["partial')
                raise OSError("write failed")

            with patch.object(companions.json, "dump", side_effect=partial_write):
                with self.assertRaisesRegex(OSError, "write failed"):
                    companions.prune_dropped(mod, {"new.dll"})

            self.assertEqual(record.read_bytes(), original)
            self.assertEqual(list(record.parent.iterdir()), [record])

    def test_failed_record_replace_preserves_the_original_until_retry(self):
        with tempfile.TemporaryDirectory() as tmp:
            mod = Path(tmp)
            record = mod / companions.RECORD
            companions.prune_dropped(mod, {"old.dll"})
            original = record.read_bytes()

            def failed_replace(source, destination):
                self.assertEqual(destination, record)
                self.assertEqual(source.parent, record.parent)
                self.assertEqual(json.loads(source.read_text("utf-8")), ["new.dll"])
                self.assertEqual(record.read_bytes(), original)
                raise OSError("replace failed")

            with patch.object(companions.os, "replace", side_effect=failed_replace):
                with self.assertRaisesRegex(OSError, "replace failed"):
                    companions.prune_dropped(mod, {"new.dll"})

            self.assertEqual(record.read_bytes(), original)
            self.assertEqual(list(record.parent.iterdir()), [record])
            companions.prune_dropped(mod, {"new.dll"})
            self.assertEqual(json.loads(record.read_text("utf-8")), ["new.dll"])

    def retired_setup(self, tmp: str):
        zipped = make_zip({"d2rloader/plugins/x.dll": b"dll", "Other.mpq/data/sfx/a.flac": b"a"})
        root = self.project(Path(tmp), zipped)
        companions.fetch(root, download=lambda *a: zipped)
        mod = root / "game" / "mods" / "Mod"
        plugins, config = mod / "d2rloader" / "plugins", mod / "d2rloader" / "config"
        plugins.mkdir(parents=True)
        config.mkdir(parents=True)
        return root, mod, plugins, config

    def set_retired(self, root: Path, retired: list):
        manifest = json.loads((root / "companions" / "manifest.json").read_text())
        self.write_manifest(root, dict(manifest, retired=retired))

    def test_install_moves_only_the_retired_files_a_record_never_saw(self):
        with tempfile.TemporaryDirectory() as tmp:
            root, mod, plugins, config = self.retired_setup(tmp)
            # a companion laid in before the record existed; its config is named for its plugin id, not the DLL
            (plugins / "d2rl-old.dll").write_bytes(b"old")
            (config / "old-plugin-id.toml").write_text("k = 1")
            (config / "orphan.toml").write_text("k = 1")  # a retired config whose DLL went earlier
            # foreign files, a sidecar sharing the stem, and the mod's own plugin and config are not retired: they stay
            for f in ("foreign.dll", "d2rl-old.notes.txt", "mine.dll"):
                (plugins / f).write_bytes(b"keep")
            (config / "mine.toml").write_text("k = 1")
            backup = root / "backup"
            self.set_retired(root, ["d2rloader/plugins/d2rl-old.dll", "d2rloader/config/old-plugin-id.toml",
                                    "d2rloader/config/orphan.toml", "d2rloader/plugins/x.dll", "d2rloader/plugins/gone.dll"])
            moved = companions.overlay(root, mod, prune=True, backup=backup)
            # x.dll is listed again, so it stays; gone.dll is absent
            self.assertEqual([m.split(" -> ")[0] for m in moved], ["d2rloader/config/old-plugin-id.toml",
                             "d2rloader/config/orphan.toml", "d2rloader/plugins/d2rl-old.dll"])
            self.assertEqual((backup / "d2rloader" / "plugins" / "d2rl-old.dll").read_bytes(), b"old")
            self.assertTrue((backup / "d2rloader" / "config" / "orphan.toml").is_file())
            self.assertEqual(sorted(p.name for p in plugins.iterdir()), ["d2rl-old.notes.txt", "foreign.dll", "mine.dll", "x.dll"])
            self.assertEqual(sorted(p.name for p in config.iterdir()), ["filter.json", "mine.toml"])
            self.assertEqual(companions.overlay(root, mod, prune=True, backup=backup), [])
            # a backup inside the game folder, and a bad retired path, are refused
            with self.assertRaises(companions.CompanionError):
                companions.overlay(root, mod, prune=True, backup=root / "game" / "bk")
            self.set_retired(root, ["../escape.dll"])
            with self.assertRaises(companions.CompanionError):
                companions.load_manifest(root)

    def test_the_mods_own_plugin_on_a_recorded_or_retired_path_survives(self):
        with tempfile.TemporaryDirectory() as tmp:
            root, mod, plugins, config = self.retired_setup(tmp)
            companions.overlay(root, mod, prune=True)  # records x.dll
            # the manifest drops x; the mod now ships its own x.dll (modkit install copied it first) and retires it
            gone_zip = make_zip({"d2rloader/plugins/y.dll": b"y"})
            manifest = json.loads((root / "companions" / "manifest.json").read_text())
            manifest["companions"] = [dict(manifest["companions"][0], asset="y.zip", sha256=hashlib.sha256(gone_zip).hexdigest(),
                                           files={"d2rloader/plugins/y.dll": "d2rloader/plugins/y.dll"})]
            self.write_manifest(root, dict(manifest, retired=["d2rloader/plugins/x.dll"]))
            companions.fetch(root, download=lambda *a: gone_zip)
            (plugins / "x.dll").write_bytes(b"mod")
            (root / "mod.json").write_text(json.dumps({"name": "Mod", "plugins": ["plugin/build/Release/x.dll"]}))
            self.assertEqual(companions.overlay(root, mod, prune=True, backup=root / "backup"), ["Mod.mpq/data/sfx/a.flac"])
            self.assertEqual((plugins / "x.dll").read_bytes(), b"mod")

    def test_prune_never_goes_through_a_junction(self):
        with tempfile.TemporaryDirectory() as tmp:
            root, mod, plugins, config = self.retired_setup(tmp)
            outside = root / "outside"
            (outside / "plugins").mkdir(parents=True)
            (outside / "plugins" / "old.dll").write_bytes(b"outside")
            (outside / "x.dll").write_bytes(b"outside")
            # a junction inside the mod folder (a linked data folder): recorded and retired paths through it stay
            link_dir(mod / "linked", outside)
            (mod / "real").mkdir()
            (mod / "real" / "x.dll").write_bytes(b"inside")
            link_dir(mod / "inner", mod / "real")  # a link to another folder inside the mod
            companions.overlay(root, mod, prune=True)
            record = mod / companions.RECORD
            record.write_text(json.dumps(json.loads(record.read_text()) + ["linked/x.dll", "inner/x.dll"]))
            self.set_retired(root, ["linked/plugins/old.dll"])
            self.assertEqual(companions.overlay(root, mod, prune=True, backup=root / "backup"), [])
            self.assertEqual((outside / "x.dll").read_bytes(), b"outside")
            self.assertEqual((mod / "real" / "x.dll").read_bytes(), b"inside")
            self.assertEqual((outside / "plugins" / "old.dll").read_bytes(), b"outside")
            self.assertTrue((mod / "linked").is_junction() or (mod / "linked").is_symlink())
            # a backup whose d2rloader/plugins is a link (into the game) is refused before anything moves
            (plugins / "old.dll").write_bytes(b"old")
            self.set_retired(root, ["d2rloader/plugins/old.dll"])
            backup = root / "backup2"
            (backup / "d2rloader").mkdir(parents=True)
            link_dir(backup / "d2rloader" / "plugins", root / "game")
            with self.assertRaises(companions.CompanionError):
                companions.overlay(root, mod, prune=True, backup=backup)
            self.assertEqual((plugins / "old.dll").read_bytes(), b"old")
            self.assertFalse((root / "game" / "old.dll").exists())

    def test_other_spellings_of_the_mods_own_plugin_path_never_prune_it(self):
        with tempfile.TemporaryDirectory() as tmp:
            root, mod, plugins, config = self.retired_setup(tmp)
            (root / "mod.json").write_text(json.dumps({"name": "Mod", "plugins": ["plugin/build/Release/mine.dll"]}))
            spellings = ["d2rloader/./plugins/mine.dll", r"D2RLoader\Plugins\MINE.dll", "./d2rloader/plugins/mine.dll",
                         "d2rloader/plugins/x/../mine.dll"]
            self.set_retired(root, spellings[:3])
            companions.overlay(root, mod, prune=True, backup=root / "backup")
            (plugins / "mine.dll").write_bytes(b"mod")
            record = mod / companions.RECORD
            record.write_text(json.dumps(json.loads(record.read_text()) + spellings))
            # x.dll recorded as another spelling is still given: kept too
            record.write_text(json.dumps(json.loads(record.read_text()) + ["D2RLOADER/plugins/./X.DLL"]))
            self.assertEqual(companions.overlay(root, mod, prune=True, backup=root / "backup"), [])
            self.assertEqual((plugins / "mine.dll").read_bytes(), b"mod")
            self.assertTrue((plugins / "x.dll").is_file())

    def test_a_linked_mod_folder_or_backup_root_is_refused_and_nothing_moves(self):
        with tempfile.TemporaryDirectory() as tmp:
            root, mod, plugins, config = self.retired_setup(tmp)
            (plugins / "old.dll").write_bytes(b"old")
            (config / "old.toml").write_text("k = 1")
            self.set_retired(root, ["d2rloader/config/old.toml", "d2rloader/plugins/old.dll"])
            # the mod folder itself a junction: its target loses nothing
            linked = root / "game" / "mods" / "Linked"
            link_dir(linked, mod)
            with self.assertRaises(companions.CompanionError):
                companions.overlay(root, linked, prune=True, backup=root / "backup")
            self.assertEqual(companions.prune_dropped(linked, set()), [])
            # a backup root that is itself a junction (to another folder outside the game)
            elsewhere = root / "elsewhere"
            elsewhere.mkdir()
            link_dir(root / "bk-link", elsewhere)
            with self.assertRaises(companions.CompanionError):
                companions.overlay(root, mod, prune=True, backup=root / "bk-link")
            # only the later destination (plugins) is linked: the earlier config must not move either
            backup = root / "bk"
            (backup / "d2rloader").mkdir(parents=True)
            link_dir(backup / "d2rloader" / "plugins", elsewhere)
            with self.assertRaises(companions.CompanionError):
                companions.overlay(root, mod, prune=True, backup=backup)
            self.assertTrue((plugins / "old.dll").is_file() and (config / "old.toml").is_file())
            self.assertEqual(list(elsewhere.iterdir()), [])
            self.assertFalse((backup / "d2rloader" / "config").exists())

    def test_overlay_rejects_cached_loader_config_before_copying(self):
        for cached_path in ("d2rloader/config/d2rloader.toml", "D2RLoader/Config/D2RLoader.TOML",
                            "d2rloader/config/D2RLOA~1.TOM"):
            with self.subTest(cached_path=cached_path), tempfile.TemporaryDirectory() as tmp:
                root = self.project(Path(tmp), b"")
                cache = root / "generated" / "companions"
                cached_config = cache / cached_path
                cached_config.parent.mkdir(parents=True)
                cached_config.write_bytes(b"[loader]\r\nfrom_cache = true\r\n")
                (cache / "extra.txt").write_bytes(b"cached extra file")
                mod = root / "game" / "mods" / "Mod"
                installed_config = mod / "d2rloader" / "config" / "d2rloader.toml"
                installed_config.parent.mkdir(parents=True)
                original = b"[loader]\r\nplayer_setting = true\r\n"
                installed_config.write_bytes(original)

                with self.assertRaisesRegex(companions.CompanionError, r"would overwrite d2rloader\.toml"):
                    companions.overlay(root, mod)

                self.assertEqual(installed_config.read_bytes(), original)
                self.assertFalse((mod / "extra.txt").exists())

    def test_overlay_copies_project_files_into_the_mod_folder(self):
        zipped = make_zip({"d2rloader/plugins/x.dll": b"dll", "Other.mpq/data/sfx/a.flac": b"a"})
        with tempfile.TemporaryDirectory() as tmp:
            root = self.project(Path(tmp), zipped)
            companions.fetch(root, download=lambda *a: zipped)
            manifest = json.loads((root / "companions" / "manifest.json").read_text())
            manifest["project_files"] = {"companions/x/sig.txt": "{mod}.mpq/data/x/sig.txt"}
            self.write_manifest(root, manifest)
            mod = root / "game" / "mods" / "Mod"
            with self.assertRaises(companions.CompanionError):  # the source is not there yet
                companions.overlay(root, mod)
            (root / "companions" / "x").mkdir()
            (root / "companions" / "x" / "sig.txt").write_text("rows")
            companions.overlay(root, mod)
            self.assertEqual((mod / "Mod.mpq" / "data" / "x" / "sig.txt").read_text(), "rows")

    def test_project_files_must_stay_inside_the_project_and_the_mod_folder(self):
        zipped = make_zip({"d2rloader/plugins/x.dll": b"dll", "Other.mpq/data/sfx/a.flac": b"a"})
        for src, dst in (("../x.txt", "a.txt"), ("a.txt", "../x.txt"), ("a.txt", "C:/x.txt"), ("/a.txt", "a.txt")):
            with tempfile.TemporaryDirectory() as tmp:
                root = self.project(Path(tmp), zipped)
                manifest = json.loads((root / "companions" / "manifest.json").read_text())
                manifest["project_files"] = {src: dst}
                self.write_manifest(root, manifest)
                with self.assertRaises(companions.CompanionError, msg=(src, dst)):
                    companions.load_manifest(root)

    def test_no_loader_settings_leaves_the_config_alone(self):
        zipped = make_zip({"d2rloader/plugins/x.dll": b"dll", "Other.mpq/data/sfx/a.flac": b"a"})
        with tempfile.TemporaryDirectory() as tmp:
            root = self.project(Path(tmp), zipped)
            companions.fetch(root, download=lambda *a: zipped)
            mod = root / "game" / "mods" / "Mod"
            companions.overlay(root, mod)
            self.assertFalse((mod / "d2rloader" / "config" / "d2rloader.toml").exists())

    def test_settings_values_are_written_as_toml(self):
        with tempfile.TemporaryDirectory() as tmp:
            toml = Path(tmp) / "d2rloader.toml"
            companions.apply_settings(toml, {"a.b": {"on": True, "off": False, "n": 3, "s": 'x"y'}})
            self.assertEqual(toml.read_text(), '[a.b]\non = true\noff = false\nn = 3\ns = "x\\"y"\n')

    def test_filter_tables_union_and_fill(self):
        manifest = {"companions": [{"filter_tables": ["armor", "misc"]}, {}, {"filter_tables": ["misc", "skills"]}]}
        self.assertEqual(companions.filter_tables(manifest), ["armor", "misc", "skills"])
        with tempfile.TemporaryDirectory() as tmp:
            excel = Path(tmp) / "excel"
            excel.mkdir()
            (excel / "armor.txt").write_bytes(b"ours")
            filled = companions.fill_tables(excel, lambda rel: rel.encode(), TABLES)
            self.assertEqual(filled, [t for t in TABLES if t != "armor"])
            self.assertEqual((excel / "armor.txt").read_bytes(), b"ours")
            self.assertEqual((excel / "misc.txt").read_bytes(), b"data/global/excel/misc.txt")
            self.assertEqual(companions.fill_tables(excel, lambda rel: b"", []), [])

    def test_example_manifest_loads(self):
        example = Path(__file__).resolve().parent.parent / "release" / "companions.example.json"
        data = json.loads(example.read_text("utf-8"))
        self.assertEqual(len(companions.filter_tables(data)), 6)
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / "companions").mkdir()
            (Path(tmp) / "companions" / "manifest.json").write_text(example.read_text("utf-8"))
            self.assertEqual(len(companions.load_manifest(Path(tmp))["companions"]), 4)


if __name__ == "__main__":
    unittest.main()
