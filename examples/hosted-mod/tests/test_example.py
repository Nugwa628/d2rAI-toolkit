"""Hosted-tier example tests: a synthetic fixture, and the pinned toolkit found through D2R_TOOLKIT."""
from __future__ import annotations

import os
import sys
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "tools"))

from count_rows import count_rows


class HostedExampleTests(unittest.TestCase):
    def test_fixture_rows(self):
        self.assertEqual(count_rows(HERE / "fixture.txt"), 2)

    # CI must not skip this: a skipped test reads as passing
    @unittest.skipIf(not os.environ.get("D2R_TOOLKIT") and not os.environ.get("CI"), "D2R_TOOLKIT not set (local run)")
    def test_pinned_toolkit_is_found(self):
        sys.path.insert(0, os.path.join(os.environ["D2R_TOOLKIT"], "tools"))
        from toolkit_path import find_toolkit

        self.assertEqual(find_toolkit(HERE).resolve(), Path(os.environ["D2R_TOOLKIT"]).resolve())


if __name__ == "__main__":
    unittest.main()
