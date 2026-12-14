"""Tests for release/release_validate.py: the launcher validator's arguments for a staged dist/. Synthetic files only."""
import io
import json
import sys
import tempfile
import unittest
from contextlib import redirect_stderr
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "release"))
import release_validate as rv  # noqa: E402


def dist(tmp, packs, names) -> Path:
    d = Path(tmp)
    (d / "release-manifest.json").write_text(json.dumps({"packs": packs}))
    (d / "feed.json").write_text("{}")
    (d / "SHA256SUMS").write_text("".join(f"00  {n}\n" for n in names), "utf-8")
    return d


class ValidatorArgs(unittest.TestCase):
    def test_packs_not_uploaded_are_reused(self):
        with tempfile.TemporaryDirectory() as tmp:
            d = dist(tmp, [{"content_id": "aa"}, {"content_id": "bb"}, {"content_id": "cc"}],
                     ["pack-bb.7z", "release-manifest.json"])
            args = rv.validator_args(d)
            self.assertEqual([Path(a).name for a in args[:3]], ["release-manifest.json", "feed.json", "pack-bb.7z"])
            self.assertEqual(args[3:], ["--reused", "aa", "cc"])

    def test_the_complete_archive_is_given_beside_the_packs_and_nexus_is_not(self):
        with tempfile.TemporaryDirectory() as tmp:
            d = dist(tmp, [{"content_id": "aa"}], ["MyMod-1.0.7z", "MyMod-1.0-nexus.7z", "pack-aa.7z"])
            self.assertEqual([Path(a).name for a in rv.validator_args(d)[2:]], ["MyMod-1.0.7z", "pack-aa.7z"])

    def test_schema_3_gives_its_archive(self):
        with tempfile.TemporaryDirectory() as tmp:
            d = dist(tmp, [], ["MyMod-1.0.7z", "release-manifest.json"])
            self.assertEqual([Path(a).name for a in rv.validator_args(d)[2:]], ["MyMod-1.0.7z"])


class Main(unittest.TestCase):
    def run_main(self, code):
        with tempfile.TemporaryDirectory() as tmp, mock.patch.dict("os.environ", {rv.VALIDATOR_ENV: "validate.exe"}), \
                mock.patch("subprocess.run", return_value=mock.Mock(returncode=code)) as run:
            d = dist(tmp, [], ["MyMod-1.0.7z"])
            rc = rv.main([str(d)])
        self.assertEqual(run.call_args.args[0][0], "validate.exe")
        return rc

    def test_the_validator_exit_code_is_returned(self):
        self.assertEqual(self.run_main(0), 0)
        self.assertEqual(self.run_main(3), 3)

    def test_no_validator_or_no_dist_is_a_usage_error(self):
        with mock.patch.dict("os.environ", {rv.VALIDATOR_ENV: ""}), redirect_stderr(io.StringIO()):
            self.assertEqual(rv.main(["dist"]), 2)
        with mock.patch.dict("os.environ", {rv.VALIDATOR_ENV: "validate.exe"}), redirect_stderr(io.StringIO()):
            self.assertEqual(rv.main([]), 2)


if __name__ == "__main__":
    unittest.main()
