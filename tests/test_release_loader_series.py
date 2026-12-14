"""catalog.loader_series (#391, launcher #313): releases declare a D2RLoader MAJOR.MINOR series, not exact patches.
Checked against the launcher's shared fixtures (tests/fixtures/launcher-loader-series/, copied from the commit in its
SOURCE file; never edit the copy)."""
import copy
import json
import unittest
from pathlib import Path

from test_release_catalog import CatalogBase, catalog_cfg  # also puts release/ on sys.path

import github_release as gr  # noqa: E402
import package_release as pr  # noqa: E402
import release_config  # noqa: E402

FIXTURES = Path(__file__).resolve().parent / "fixtures" / "launcher-loader-series"


def load(path: Path):
    return json.loads(path.read_bytes())


class LauncherFixtureTests(unittest.TestCase):
    def test_source_names_the_launcher_commit(self):
        repo, commit = (FIXTURES / "SOURCE").read_text("utf-8").split()
        self.assertEqual(repo, "https://github.com/synpoox/resurrected-launcher")
        self.assertRegex(commit, r"^[0-9a-f]{40}$")

    def test_valid_manifests_pass(self):
        valid = sorted((FIXTURES / "valid").glob("*.json"))
        self.assertEqual(len(valid), 3)
        for p in valid:
            with self.subTest(p.name):
                self.assertEqual(pr.catalog_problems(load(p)), [])

    def test_every_invalid_manifest_fails(self):
        invalid = sorted((FIXTURES / "invalid").glob("*.json"))
        self.assertEqual(len(invalid), 9)
        for p in invalid:
            with self.subTest(p.name):
                self.assertNotEqual(pr.catalog_problems(load(p)), [])

    def test_series_syntax_matches_the_launcher(self):
        for s in ("1.4", "0.4", "2.0", "10.12"):
            self.assertTrue(release_config.SERIES_RE.fullmatch(s), s)
        for s in ("1.4.0", "1.04", "01.4", "1", "1.4-beta", "v1.4", "1.4 ", ""):
            self.assertFalse(release_config.SERIES_RE.fullmatch(s), s)


class ConfigTests(unittest.TestCase):
    def cfg(self, **catalog):
        cfg = catalog_cfg()
        cfg["catalog"].update(catalog)
        return cfg

    def test_series_is_checked(self):
        release_config.validate(self.cfg(loader_series=["1.4", "1.5"]))
        for bad in (["1.4.0"], ["1.04"], ["1.4", "1.4"], "1.4", [1.4]):
            with self.subTest(bad), self.assertRaises(release_config.ConfigError):
                release_config.validate(self.cfg(loader_series=bad))

    def test_series_replaces_every_exact_pin(self):
        for key, value in (("loader_versions", ["1.4.0-beta"]), ("loader_files", [{"path": "D2RLoader.exe"}])):
            with self.subTest(key), self.assertRaisesRegex(release_config.ConfigError, key):
                release_config.validate(self.cfg(loader_series=["1.4"], **{key: value}))
        cfg = self.cfg(loader_series=["1.4"])
        cfg["stage"]["loader_from_game"] = True
        with self.assertRaisesRegex(release_config.ConfigError, "loader_from_game"):
            release_config.validate(cfg)

    def test_loader_label(self):
        self.assertEqual(release_config.loader_label(self.cfg(loader_series=["1.4"])), "1.4.x")
        self.assertEqual(release_config.loader_label(self.cfg(loader_series=["1.4", "1.5"])), "1.4.x or 1.5.x")
        self.assertEqual(release_config.loader_label(self.cfg()), release_config.DEFAULTS["d2rloader"]["version"])


class GenerationTests(CatalogBase):
    def test_series_release_pins_no_loader(self):
        self.cfg["catalog"].update(loader_series=["1.4"], loader_files=[])
        man, b, feed = self.generate()
        self.assertEqual(pr.catalog_problems(man, feed, b), [])
        self.assertEqual(set(man["compatibility"]), {"game_builds", "loader_series", "required_settings"})
        self.assertEqual(man["compatibility"]["loader_series"], ["1.4"])
        self.assertNotIn("1.3.1", json.dumps(man))  # no stale exact version anywhere

    def test_series_release_needs_no_loader_files_and_no_per_patch_config(self):
        self.cfg["catalog"].update(loader_series=["1.4"], loader_files=[])
        notes = self.tmp / "notes.md"
        notes.write_text("Notes.", encoding="utf-8")
        _, _, problems = pr.catalog_inputs(self.cfg, "1.2.3-alpha", [self.exe], notes)
        self.assertEqual(problems, [])
        # The same config packages the next patch's release unchanged: nothing names a loader patch.
        self.assertEqual(self.cfg["catalog"]["loader_versions"], [])

    def test_exact_pin_release_is_unchanged(self):
        man, b, feed = self.generate()
        self.assertEqual(pr.catalog_problems(man, feed, b), [])
        c = man["compatibility"]
        self.assertEqual(set(c), {"game_builds", "loader_versions", "loader_builds", "required_settings"})
        self.assertEqual(c["loader_versions"], [release_config.DEFAULTS["d2rloader"]["version"]])
        self.assertEqual(len(c["loader_builds"]), 1)

    def test_validator_refuses_mixed_or_bad_series(self):
        self.cfg["catalog"].update(loader_series=["1.4"], loader_files=[])
        man, _, _ = self.generate()
        for change in ({"loader_versions": ["1.4.0"]}, {"loader_builds": []}, {"loader_series": []},
                       {"loader_series": ["1.4.0"]}, {"loader_series": ["1.4", "1.4"]}, {"loader_series": None}):
            m = copy.deepcopy(man)
            m["compatibility"].update(change)
            with self.subTest(change):
                self.assertNotEqual(pr.catalog_problems(m), [])

    def test_release_page_names_the_series(self):
        self.cfg["catalog"].update(loader_series=["1.4"], loader_files=[])
        man, _, _ = self.generate()
        self.assertIn("D2RLoader 1.4.x (https://d2rloader.net/download.html)", gr.assets_body(self.cfg, man, ""))


if __name__ == "__main__":
    unittest.main()
